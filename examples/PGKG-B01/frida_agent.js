'use strict';

// Execution events only: Stalker "compile" events are deliberately not enabled.
// The main-thread Interceptor is a scope boundary, not a second call counter.
const state = {
  batches: 0,
  mainEntries: 0,
  following: false,
  module: null
};

function fail(kind, error) {
  send({ kind: 'agent-error', where: kind, error: String(error), stack: error.stack || null });
}

function emitExecutionEvents(data) {
  try {
    // Frida 17 omits the event-kind tag when annotate=false.
    const events = Stalker.parse(data, { annotate: true, stringify: true });
    send({ kind: 'stalker-batch', batch: state.batches++, events: events });
  } catch (error) {
    fail('Stalker.parse', error);
  }
}

function start(config) {
  const module = Process.getModuleByName(config.moduleName);
  state.module = module;
  const mainAddress = module.base.add(ptr(config.mainRva));

  send({
    kind: 'agent-ready',
    module: {
      name: module.name,
      path: module.path,
      base: module.base.toString(),
      size: module.size
    },
    mainAddress: mainAddress.toString(),
    eventKinds: ['block', 'call']
  });

  Interceptor.attach(mainAddress, {
    onEnter(args) {
      state.mainEntries++;
      this.traceScope = true;
      send({ kind: 'main-enter', entry: state.mainEntries, threadId: this.threadId });
      try {
        Stalker.follow(this.threadId, {
          events: { block: true, call: true },
          onReceive: emitExecutionEvents
        });
        state.following = true;
      } catch (error) {
        this.traceScope = false;
        fail('Stalker.follow', error);
      }
    },
    onLeave(retval) {
      if (!this.traceScope)
        return;
      try {
        Stalker.flush();
        Stalker.unfollow(this.threadId);
        state.following = false;
        send({
          kind: 'main-leave',
          entry: state.mainEntries,
          threadId: this.threadId,
          retval: retval.toString()
        });
      } catch (error) {
        fail('Stalker.unfollow', error);
      }
    }
  });
}

rpc.exports.start = start;
