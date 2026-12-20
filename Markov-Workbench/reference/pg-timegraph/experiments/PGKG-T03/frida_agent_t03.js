'use strict';

/* PGKG-T03: raw GIN inputs across pending, lossy, shim and composite contexts. */
const OFFSETS = {
  key_nentries: 0,
  key_nuserentries: 4,
  key_scanEntry: 8,
  key_requiredEntries: 16,
  key_nrequired: 24,
  key_additionalEntries: 32,
  key_nadditional: 40,
  key_entryRes: 48,
  key_boolConsistentFn: 56,
  key_triConsistentFn: 64,
  key_curItem: 140,
  key_curItemMatches: 146,
  key_recheckCurItem: 147,
  key_isFinished: 148,
  entry_queryKey: 0,
  entry_queryCategory: 8,
  entry_isPartialMatch: 9,
  entry_searchMode: 28,
  entry_strategy: 24,
  entry_attnum: 32,
  entry_curItem: 40,
  entry_predictNumberResult: 688,
  pending_item: 8
};

let currentTag = 'untagged';
let sequence = 0;
const scanContexts = {};
const wrapperContexts = {};
const pendingActive = {};
const pendingRows = {};

function emit(name, phase, data) {
  send({kind: 'pgkg-t03-trace', sequence: sequence++, tag: currentTag,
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

function callerInfo(address) {
  const module = Process.findModuleByAddress(address);
  const symbol = DebugSymbol.fromAddress(address);
  return {
    address: address.toString(),
    module: module === null ? null : module.name,
    module_relative: module === null ? null : address.sub(module.base).toString(),
    symbol: symbol === null ? null : symbol.toString(),
    function_name: symbol === null ? null : symbol.name
  };
}

function itemPointer(block, offset) {
  return {
    block,
    offset,
    ctid: `(${block},${offset})`,
    lossy_page: offset === 65535,
    exact: offset !== 0 && offset !== 65535 && block !== 0xffffffff
  };
}

function readItemPointer(address) {
  const hi = address.readU16();
  const lo = address.add(2).readU16();
  const offset = address.add(4).readU16();
  const block = ((hi << 16) | lo) >>> 0;
  return itemPointer(block, offset);
}

function readItemPointerValue(value) {
  const raw = Number(BigInt(value.toString()));
  const block = raw >>> 0;
  const offset = Math.floor(raw / 4294967296) & 0xffff;
  return itemPointer(block, offset);
}

function entryInfo(pointer) {
  return {
    pointer: pointer.toString(),
    query_key_uint32_le: pointer.add(OFFSETS.entry_queryKey).readU32(),
    query_category: pointer.add(OFFSETS.entry_queryCategory).readS32(),
    is_partial_match: pointer.add(OFFSETS.entry_isPartialMatch).readU8() !== 0,
    search_mode: pointer.add(OFFSETS.entry_searchMode).readS32(),
    strategy: pointer.add(OFFSETS.entry_strategy).readU16(),
    attnum: pointer.add(OFFSETS.entry_attnum).readU16(),
    current_item: readItemPointer(pointer.add(OFFSETS.entry_curItem)),
    predicted_items: pointer.add(OFFSETS.entry_predictNumberResult).readU32()
  };
}

function readEntryArray(pointer, count) {
  const result = [];
  if (pointer.isNull() || count <= 0 || count > 4096) return result;
  for (let i = 0; i < count; i++) result.push(entryInfo(pointer.add(i * 8).readPointer()));
  return result;
}

function partitionInfo(key) {
  const nentries = key.add(OFFSETS.key_nentries).readU32();
  const nrequired = key.add(OFFSETS.key_nrequired).readS32();
  const nadditional = key.add(OFFSETS.key_nadditional).readS32();
  return {
    nentries,
    nuserentries: key.add(OFFSETS.key_nuserentries).readU32(),
    nrequired,
    nadditional,
    scan_entries: readEntryArray(key.add(OFFSETS.key_scanEntry).readPointer(), nentries),
    required_entries: readEntryArray(key.add(OFFSETS.key_requiredEntries).readPointer(), nrequired),
    additional_entries: readEntryArray(key.add(OFFSETS.key_additionalEntries).readPointer(), nadditional)
  };
}

function readEntryRes(key) {
  const count = key.add(OFFSETS.key_nentries).readU32();
  const pointer = key.add(OFFSETS.key_entryRes).readPointer();
  const result = [];
  for (let i = 0; i < count && i < 4096; i++) result.push(pointer.add(i).readU8());
  return result;
}

function push(map, threadId, value) {
  if (map[threadId] === undefined) map[threadId] = [];
  map[threadId].push(value);
}

function pop(map, threadId) {
  const stack = map[threadId] || [];
  return stack.pop();
}

function top(map, threadId) {
  const stack = map[threadId] || [];
  return stack.length === 0 ? null : stack[stack.length - 1];
}

function wrappers(threadId) {
  return wrapperContexts[threadId] || [];
}

function phaseAndTid(threadId, key) {
  if (pendingActive[threadId] && pendingRows[threadId] !== undefined && pendingRows[threadId] !== null)
    return {phase: 'pending_heap_row', tid: pendingRows[threadId]};
  const context = top(scanContexts, threadId);
  const phase = context === null ? 'unknown' : context.kind;
  return {
    phase,
    tid: phase === 'candidate_keyGetItem' && key !== null ? readItemPointer(key.add(OFFSETS.key_curItem)) : null
  };
}

function outerWrapper(threadId) {
  const stack = wrappers(threadId);
  return stack.length === 0 ? null : stack[0];
}

function wrapperPath(threadId) {
  return wrappers(threadId).map(item => item.name);
}

function parentWrapperId(threadId) {
  const stack = wrappers(threadId);
  for (let i = stack.length - 1; i >= 0; i--)
    if (stack[i].call_id !== null && stack[i].call_id !== undefined) return stack[i].call_id;
  return null;
}

function installWrapper(name, isShim) {
  hook('postgres', name, {
    enter(args) {
      this.key = args[0];
      this.callId = isShim ? sequence : null;
      const context = {name, key: this.key, caller: callerInfo(this.returnAddress), call_id: this.callId};
      push(wrapperContexts, this.threadId, context);
      const where = phaseAndTid(this.threadId, this.key);
      this.phase = where.phase;
      this.tid = where.tid;
      if (isShim) {
        emit(name, 'enter', {
          call_id: this.callId,
          check_domain: 'ternary_storage',
          check_codes: readEntryRes(this.key),
          caller: context.caller,
          immediate_caller: callerInfo(this.returnAddress),
          wrapper_path: wrapperPath(this.threadId),
          phase: this.phase,
          tid: this.tid,
          key: this.key.toString()
        });
      }
    },
    leave(retval) {
      const context = pop(wrapperContexts, this.threadId);
      if (isShim) {
        emit(name, 'leave', {
          call_id: this.callId,
          result_code: (retval.toUInt32() & 0xff),
          recheck_cur_item_code: this.key.add(OFFSETS.key_recheckCurItem).readU8(),
          phase: this.phase,
          tid: this.tid,
          key: this.key.toString(),
          outer_wrapper: context === undefined ? null : context.name
        });
      }
    }
  });
}

installWrapper('directBoolConsistentFn', false);
installWrapper('directTriConsistentFn', false);
installWrapper('shimBoolConsistentFn', true);
installWrapper('shimTriConsistentFn', true);

hook('postgres', 'startScanKey', {
  enter(args) {
    this.key = args[2];
    push(scanContexts, this.threadId, {kind: 'scan_organization', key: this.key});
    emit('startScanKey', 'enter', {key: this.key.toString(), tid: null, partition_status: 'not_finalized'});
  },
  leave(_) {
    pop(scanContexts, this.threadId);
    emit('startScanKey', 'leave', {
      key: this.key.toString(), tid: null, partition_status: 'finalized',
      partition: partitionInfo(this.key)
    });
  }
});

hook('postgres', 'keyGetItem', {
  enter(args) {
    this.key = args[2];
    this.advancePast = readItemPointerValue(args[3]);
    push(scanContexts, this.threadId, {kind: 'candidate_keyGetItem', key: this.key});
    emit('keyGetItem', 'enter', {key: this.key.toString(), advance_past: this.advancePast});
  },
  leave(_) {
    pop(scanContexts, this.threadId);
    emit('keyGetItem', 'leave', {
      key: this.key.toString(),
      current_item: readItemPointer(this.key.add(OFFSETS.key_curItem)),
      cur_item_matches_code: this.key.add(OFFSETS.key_curItemMatches).readU8(),
      recheck_cur_item_code: this.key.add(OFFSETS.key_recheckCurItem).readU8(),
      is_finished_code: this.key.add(OFFSETS.key_isFinished).readU8()
    });
  }
});

hook('postgres', 'scanGetItem', {
  enter(args) {
    this.item = args[2];
    this.recheck = args[3];
  },
  leave(retval) {
    emit('scanGetItem', 'leave', {
      found: (retval.toUInt32() & 0xff) !== 0,
      item: (retval.toUInt32() & 0xff) !== 0 ? readItemPointer(this.item) : null,
      recheck_code: (retval.toUInt32() & 0xff) !== 0 ? this.recheck.readU8() : null
    });
  }
});

hook('postgres', 'scanPendingInsert', {
  enter(_) {
    pendingActive[this.threadId] = true;
    pendingRows[this.threadId] = null;
    emit('scanPendingInsert', 'enter', {caller: callerInfo(this.returnAddress)});
  },
  leave(_) {
    emit('scanPendingInsert', 'leave', {});
    pendingActive[this.threadId] = false;
    pendingRows[this.threadId] = null;
  }
});

hook('postgres', 'collectMatchesForHeapRow', {
  enter(args) {
    this.pos = args[1];
    this.tid = readItemPointer(this.pos.add(OFFSETS.pending_item));
  },
  leave(retval) {
    const matched = (retval.toUInt32() & 0xff) !== 0;
    pendingRows[this.threadId] = matched ? this.tid : null;
    emit('collectMatchesForHeapRow', 'leave', {
      result_code: matched ? 1 : 0,
      tid: this.tid,
      caller: callerInfo(this.returnAddress),
      semantics: 'entry presence prefilter; not a consistency verdict'
    });
  }
});

function installConsistency(moduleName, name, domain) {
  hook(moduleName, name, {
    enter(args) {
      const fcinfo = args[0];
      const check = fcArg(fcinfo, 0).value;
      const nkeys = fcArg(fcinfo, 3).value.toInt32();
      const checkCodes = [];
      for (let i = 0; i < nkeys && i < 4096; i++) checkCodes.push(check.add(i).readU8());
      const outer = outerWrapper(this.threadId);
      const key = outer === null ? null : outer.key;
      const where = phaseAndTid(this.threadId, key);
      this.callId = sequence;
      this.key = key;
      this.phase = where.phase;
      this.tid = where.tid;
      this.strategy = fcArg(fcinfo, 1).value.toInt32();
      const caller = outer === null ? callerInfo(this.returnAddress) : outer.caller;
      emit(name, 'enter', {
        call_id: this.callId,
        strategy: this.strategy,
        nkeys,
        check_domain: domain,
        check_codes: checkCodes,
        caller,
        immediate_caller: callerInfo(this.returnAddress),
        wrapper_path: wrapperPath(this.threadId),
        parent_wrapper_id: parentWrapperId(this.threadId),
        phase: this.phase,
        key: key === null ? null : key.toString(),
        tid: this.tid,
        partition_status: this.phase === 'candidate_keyGetItem' ? 'finalized' : 'not_finalized',
        partition: this.phase === 'candidate_keyGetItem' && key !== null ? partitionInfo(key) : null
      });
    },
    leave(retval) {
      emit(name, 'leave', {
        call_id: this.callId,
        strategy: this.strategy,
        result_code: (retval.toUInt32() & 0xff),
        check_domain: domain,
        phase: this.phase,
        tid: this.tid,
        cur_item_matches_code: this.key === null ? null : this.key.add(OFFSETS.key_curItemMatches).readU8(),
        recheck_cur_item_code: this.key === null ? null : this.key.add(OFFSETS.key_recheckCurItem).readU8()
      });
    }
  });
}

installConsistency('pg_trgm.so', 'gin_trgm_consistent', 'boolean');
installConsistency('pg_trgm.so', 'gin_trgm_triconsistent', 'ternary');
installConsistency('postgres', 'gin_tsquery_consistent', 'boolean');
installConsistency('postgres', 'gin_tsquery_triconsistent', 'ternary');

rpc.exports = {
  settag(tag) { currentTag = String(tag); return currentTag; }
};
send({kind: 'pgkg-t03-agent-ready'});
