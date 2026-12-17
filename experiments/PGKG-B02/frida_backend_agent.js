/* Bounded execution observation of one static PostgreSQL function. */
'use strict';

const moduleName = '__MODULE_NAME__';
const targetRva = __TARGET_RVA__;
const functionSize = __FUNCTION_SIZE__;
const module = Process.getModuleByName(moduleName);
const base = module.base;
const target = base.add(targetRva);
const limit = targetRva + functionSize;
let entryCount = 0;

function inTarget(addressText) {
  const value = ptr(addressText).sub(base).toUInt32();
  return value >= targetRva && value < limit;
}

send({
  kind: 'ready',
  module: {
    name: module.name,
    path: module.path,
    base: base.toString(),
    size: module.size
  },
  targetRva: targetRva,
  functionSize: functionSize
});

Interceptor.attach(target, {
  onEnter(args) {
    entryCount += 1;
    const runId = entryCount;
    const threadId = this.threadId;
    this.runId = runId;
    send({
      kind: 'enter',
      runId: runId,
      threadId: threadId,
      leaf: args[0].toString()
    });
    Stalker.follow(threadId, {
      events: { block: true, call: false, compile: false },
      onReceive(data) {
        const parsed = Stalker.parse(data, { annotate: true, stringify: true });
        const blocks = [];
        for (const event of parsed) {
          if (event[0] !== 'block' || !inTarget(event[1])) continue;
          blocks.push({
            start: event[1],
            end: event[2],
            startRva: ptr(event[1]).sub(base).toUInt32(),
            endRva: ptr(event[2]).sub(base).toUInt32()
          });
        }
        if (blocks.length > 0) send({ kind: 'blocks', runId: runId, blocks: blocks });
      }
    });
  },
  onLeave(retval) {
    Stalker.unfollow(this.threadId);
    send({ kind: 'leave', runId: this.runId, threadId: this.threadId });
  }
});
