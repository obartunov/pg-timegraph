'use strict';

let currentTag = 'untagged';
let sequence = 0;

function emit(name, phase, data) {
  send({kind: 'pgkg-t01-trace', sequence: sequence++, tag: currentTag,
        timestamp_us: Date.now() * 1000, name, phase, data});
}

function bytesHex(bytes) {
  if (bytes === null) return null;
  return Array.from(new Uint8Array(bytes), b => b.toString(16).padStart(2, '0')).join('');
}

function readBytes(address, length) {
  if (address.isNull() || length < 0 || length > 1024 * 1024) return null;
  return address.readByteArray(length);
}

function readCStringBytes(address, limit = 65536) {
  if (address.isNull()) return null;
  const bytes = [];
  for (let i = 0; i < limit; i++) {
    const b = address.add(i).readU8();
    if (b === 0) break;
    bytes.push(b);
  }
  return new Uint8Array(bytes).buffer;
}

function utf8(bytes) {
  if (bytes === null) return null;
  try { return new TextDecoder('utf-8', {fatal: false}).decode(bytes); }
  catch (_) { return null; }
}

function varlenaInfo(address) {
  const first = address.readU8();
  if ((first & 1) === 1) return {header: 1, size: first >>> 1};
  return {header: 4, size: address.readU32() >>> 2};
}

function readText(address) {
  if (address.isNull()) return null;
  const info = varlenaInfo(address);
  const length = info.size - info.header;
  const bytes = readBytes(address.add(info.header), length);
  return {size: info.size, hex: bytesHex(bytes), text: utf8(bytes)};
}

function readTrgm(address) {
  if (address.isNull()) return null;
  const info = varlenaInfo(address);
  const flag = address.add(info.header).readU8();
  const result = {size: info.size, flag};
  if ((flag & 1) !== 0) {
    const count = Math.floor((info.size - info.header - 1) / 3);
    result.keys = [];
    for (let i = 0; i < count; i++) {
      const raw = readBytes(address.add(info.header + 1 + i * 3), 3);
      const a = new Uint8Array(raw);
      const printable = Array.from(a).every(b => b >= 32 && b <= 126);
      const uint = a[0] | (a[1] << 8) | (a[2] << 16);
      result.keys.push({index: i, hex: bytesHex(raw), ascii: printable ? utf8(raw) : null, uint32_le: uint >>> 0});
    }
  } else {
    result.payload_hex = bytesHex(readBytes(address.add(info.header + 1), Math.min(info.size - info.header - 1, 128)));
  }
  return result;
}

function symbol(moduleName, name) {
  const module = Process.getModuleByName(moduleName);
  const hits = module.enumerateSymbols().filter(item => item.name === name);
  if (hits.length === 0) throw new Error(`symbol not found: ${moduleName}!${name}`);
  return hits[0].address;
}

function hook(moduleName, name, callbacks) {
  Interceptor.attach(symbol(moduleName, name), {
    onEnter(args) {
      this.tag = currentTag;
      this.thread = this.threadId;
      if (callbacks.enter) callbacks.enter.call(this, args);
    },
    onLeave(retval) {
      const savedTag = currentTag;
      currentTag = this.tag;
      if (callbacks.leave) callbacks.leave.call(this, retval);
      currentTag = savedTag;
    }
  });
}

function simpleReturnHook(name) {
  hook('pg_trgm.so', name, {
    enter(args) {
      this.input = {hex: bytesHex(readBytes(args[0], args[1].toInt32())), text: utf8(readBytes(args[0], args[1].toInt32())), slen: args[1].toInt32()};
      emit(name, 'enter', this.input);
    },
    leave(retval) { emit(name, 'leave', {trgm: readTrgm(retval)}); }
  });
}

simpleReturnHook('generate_trgm');
simpleReturnHook('generate_wildcard_trgm');

hook('pg_trgm.so', 'compact_trigram', {
  enter(args) {
    this.output = args[0];
    this.input = {bytelen: args[2].toInt32(), hex: bytesHex(readBytes(args[1], args[2].toInt32())), text: utf8(readBytes(args[1], args[2].toInt32()))};
  },
  leave(_) { emit('compact_trigram', 'leave', {input: this.input, packed_hex: bytesHex(readBytes(this.output, 3))}); }
});

hook('pg_trgm.so', 'find_word', {
  enter(args) {
    this.start = args[0];
    this.length = args[1].toInt32();
    this.endword = args[2];
    this.original = readBytes(args[0], this.length);
  },
  leave(retval) {
    const begin = retval.isNull() ? null : retval.sub(this.start).toInt32();
    const end = retval.isNull() ? null : this.endword.readPointer().sub(this.start).toInt32();
    let word = null;
    if (begin !== null && end !== null) word = readBytes(this.start.add(begin), end - begin);
    emit('find_word', 'leave', {input_hex: bytesHex(this.original), begin, end, word_hex: bytesHex(word), word: utf8(word)});
  }
});

hook('postgres', 'str_tolower', {
  enter(args) {
    this.input = {nbytes: args[1].toInt32(), collation_oid: args[2].toUInt32(), hex: bytesHex(readBytes(args[0], args[1].toInt32())), text: utf8(readBytes(args[0], args[1].toInt32()))};
  },
  leave(retval) {
    const output = readCStringBytes(retval);
    emit('str_tolower', 'leave', {input: this.input, output_hex: bytesHex(output), output: utf8(output)});
  }
});

hook('pg_trgm.so', 'createTrgmNFA', {
  enter(args) {
    this.graph_out = args[2];
    this.input = {regex: readText(args[0]), collation_oid: args[1].toUInt32()};
    emit('createTrgmNFA', 'enter', this.input);
  },
  leave(retval) {
    emit('createTrgmNFA', 'leave', {trgm: readTrgm(retval), graph: this.graph_out.readPointer().toString()});
  }
});

function fcArg(fcinfo, index) {
  return {value: fcinfo.add(32 + index * 16).readPointer(), isnull: fcinfo.add(32 + index * 16 + 8).readU8() !== 0};
}

function gistLeaf(entry) {
  const page = entry.add(16).readPointer();
  const special = page.add(16).readU16();
  const flags = page.add(special + 12).readU16();
  return (flags & 1) !== 0;
}

hook('pg_trgm.so', 'gtrgm_consistent', {
  enter(args) {
    const fcinfo = args[0];
    this.entry = fcArg(fcinfo, 0).value;
    this.strategy = fcArg(fcinfo, 2).value.toInt32();
    const query = fcArg(fcinfo, 1).value;
    emit('gtrgm_consistent', 'enter', {
      strategy: this.strategy, collation_oid: fcinfo.add(24).readU32(),
      query: readText(query), leaf: gistLeaf(this.entry),
      key: readTrgm(this.entry.readPointer())
    });
  },
  leave(retval) { emit('gtrgm_consistent', 'leave', {strategy: this.strategy, result: retval.toInt32() !== 0}); }
});

hook('pg_trgm.so', 'gin_extract_query_trgm', {
  enter(args) {
    const fcinfo = args[0];
    this.nentries = fcArg(fcinfo, 1).value;
    this.strategy = fcArg(fcinfo, 2).value.toInt32();
    emit('gin_extract_query_trgm', 'enter', {query: readText(fcArg(fcinfo, 0).value), strategy: this.strategy, collation_oid: fcinfo.add(24).readU32()});
  },
  leave(retval) {
    const n = this.nentries.readS32();
    const entries = [];
    if (!retval.isNull()) {
      for (let i = 0; i < n; i++) entries.push(retval.add(i * 8).readU32());
    }
    emit('gin_extract_query_trgm', 'leave', {strategy: this.strategy, nentries: n, entries_uint32_le: entries});
  }
});

function ginConsistent(name, args, retval, phase, state) {
  if (phase === 'enter') {
    const fcinfo = args[0];
    const check = fcArg(fcinfo, 0).value;
    const strategy = fcArg(fcinfo, 1).value.toInt32();
    const nkeys = fcArg(fcinfo, 3).value.toInt32();
    const values = [];
    for (let i = 0; i < nkeys && i < 4096; i++) values.push(check.add(i).readU8() !== 0);
    state.check = values;
    state.strategy = strategy;
    emit(name, 'enter', {strategy, nkeys, check: values});
  } else {
    emit(name, 'leave', {strategy: state.strategy, result_code: retval.toInt32(), result: retval.toInt32() !== 0});
  }
}

for (const name of ['gin_trgm_consistent', 'gin_trgm_triconsistent']) {
  hook('pg_trgm.so', name, {
    enter(args) { ginConsistent(name, args, NULL, 'enter', this); },
    leave(retval) { ginConsistent(name, [], retval, 'leave', this); }
  });
}

hook('pg_trgm.so', 'trigramsMatchGraph', {
  enter(args) {
    const graph = args[0];
    const colorCount = graph.readS32();
    const groupsPointer = graph.add(8).readPointer();
    const groups = [];
    let total = 0;
    for (let i = 0; i < colorCount; i++) {
      const count = groupsPointer.add(i * 4).readS32();
      groups.push(count);
      total += count;
    }
    const check = [];
    for (let i = 0; i < total; i++) check.push(args[1].add(i).readU8() !== 0);
    emit('trigramsMatchGraph', 'enter', {colorTrigramsCount: colorCount, colorTrigramGroups: groups, check});
  },
  leave(retval) { emit('trigramsMatchGraph', 'leave', {result: retval.toInt32() !== 0}); }
});

rpc.exports = {
  settag(tag) { currentTag = String(tag); return currentTag; }
};
send({kind: 'pgkg-t01-agent-ready'});
