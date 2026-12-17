/* Bounded entry/exit observation for one backend and one named target. */
const module = Process.getModuleByName("__MODULE_NAME__");
const base = module.base;
if (base === null) {
  send({ kind: "error", error: "postgres module base not found" });
} else {
  const address = base.add(__TARGET_RVA__);
  Interceptor.attach(address, {
    onEnter(args) {
      send({ kind: "enter", target: "__TARGET_NAME__", threadId: this.threadId, timestampMs: Date.now() });
    },
    onLeave(retval) {
      send({ kind: "leave", target: "__TARGET_NAME__", threadId: this.threadId, timestampMs: Date.now() });
    }
  });
  send({
    kind: "ready",
    target: "__TARGET_NAME__",
    module: { name: module.name, base: base.toString(), path: module.path },
    scope: "entry/exit only in the attached backend; no whole-system trace"
  });
}
