/* Broad, bounded entry/exit observation in one backend. */
'use strict';
const module = Process.getModuleByName('__MODULE_NAME__');
const base = module.base;
const targets = __TARGETS_JSON__;
let attached = 0;
let sequence = 0;
for (const target of targets) {
  try {
    Interceptor.attach(base.add(target.rva), {
      onEnter(args) {
        sequence += 1;
        send({kind: 'enter', target: target.name, sequence: sequence,
              threadId: this.threadId, timestampMs: Date.now()});
      },
      onLeave(retval) {
        sequence += 1;
        send({kind: 'leave', target: target.name, sequence: sequence,
              threadId: this.threadId, timestampMs: Date.now()});
      }
    });
    attached += 1;
  } catch (error) {
    send({kind: 'attach-error', target: target.name, error: String(error)});
  }
}
send({kind: 'ready', attached: attached, candidateCount: targets.length,
      module: {name: module.name, path: module.path, base: base.toString()},
      scope: 'entry/exit in one backend over the registered broad symbol pool'});
