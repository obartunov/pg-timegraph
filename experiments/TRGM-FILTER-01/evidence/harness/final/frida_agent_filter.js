'use strict';

/* TRGM-FILTER-01: query keys, exact GIN candidates and GiST recheck projection. */
let currentTag = 'untagged';
let sequence = 0;

function emit(name, phase, data) {
  send({kind: 'trgm-filter-01-trace', sequence: sequence++, tag: currentTag,
        timestamp_us: Date.now() * 1000, name, phase, data});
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

function fcArg(fcinfo, index) {
  return {
    value: fcinfo.add(32 + index * 16).readPointer(),
    isnull: fcinfo.add(32 + index * 16 + 8).readU8() !== 0
  };
}

function bytesHex(bytes) {
  const view = new Uint8Array(bytes);
  let result = '';
  for (let i = 0; i < view.length; i++) result += view[i].toString(16).padStart(2, '0');
  return result;
}

function readText(pointer) {
  const first = pointer.readU8();
  let length;
  let offset;
  if ((first & 1) !== 0) {
    length = first >>> 1;
    offset = 1;
  } else {
    length = (pointer.readU32() >>> 2) & 0x3fffffff;
    offset = 4;
  }
  if (length < offset || length > 1048576) throw new Error(`invalid text varlena length ${length}`);
  const size = length - offset;
  return {
    utf8: pointer.add(offset).readUtf8String(size),
    hex: bytesHex(pointer.add(offset).readByteArray(size)),
    varlena_size: length
  };
}

function itemPointer(address) {
  const hi = address.readU16();
  const lo = address.add(2).readU16();
  const offset = address.add(4).readU16();
  const block = ((hi << 16) | lo) >>> 0;
  return {
    block,
    offset,
    ctid: `(${block},${offset})`,
    lossy_page: offset === 65535,
    exact: offset !== 0 && offset !== 65535 && block !== 0xffffffff
  };
}

hook('pg_trgm.so', 'gin_extract_query_trgm', {
  enter(args) {
    const fcinfo = args[0];
    this.query = readText(fcArg(fcinfo, 0).value);
    this.nentries = fcArg(fcinfo, 1).value;
    this.strategy = fcArg(fcinfo, 2).value.toInt32() & 0xffff;
    this.searchMode = fcArg(fcinfo, 6).value;
    emit('gin_extract_query_trgm', 'enter', {
      query: this.query,
      strategy: this.strategy
    });
  },
  leave(retval) {
    const nentries = this.nentries.readS32();
    const searchMode = this.searchMode.readS32();
    const keys = [];
    if (!retval.isNull()) {
      for (let i = 0; i < nentries && i < 4096; i++) keys.push(retval.add(i * 8).readU32());
    }
    emit('gin_extract_query_trgm', 'leave', {
      query: this.query,
      strategy: this.strategy,
      nentries,
      search_mode: searchMode,
      search_mode_name: searchMode === 2 ? 'GIN_SEARCH_MODE_ALL' : (searchMode === 0 ? 'GIN_SEARCH_MODE_DEFAULT' : 'OTHER'),
      keys_uint32_le: keys,
      return_is_null: retval.isNull()
    });
  }
});

hook('pg_trgm.so', 'gtrgm_consistent', {
  enter(args) {
    const fcinfo = args[0];
    this.recheck = fcArg(fcinfo, 4).value;
    this.strategy = fcArg(fcinfo, 2).value.toInt32() & 0xffff;
  },
  leave(retval) {
    emit('gtrgm_consistent', 'leave', {
      strategy: this.strategy,
      result_code: retval.toUInt32() & 0xff,
      recheck_code: this.recheck.readU8()
    });
  }
});

hook('postgres', 'scanGetItem', {
  enter(args) {
    this.item = args[2];
    this.recheck = args[3];
  },
  leave(retval) {
    const found = (retval.toUInt32() & 0xff) !== 0;
    emit('scanGetItem', 'leave', {
      found,
      item: found ? itemPointer(this.item) : null,
      recheck_code: found ? this.recheck.readU8() : null
    });
  }
});

rpc.exports = {
  settag(tag) { currentTag = String(tag); return currentTag; }
};
send({kind: 'trgm-filter-01-agent-ready'});
