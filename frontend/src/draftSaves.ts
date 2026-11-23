type Save = {
  write: () => Promise<unknown>;
  saved: () => void;
  failed: (error: Error) => void;
};

type Queue = {
  pending?: Save;
  running?: Promise<void>;
  timer?: ReturnType<typeof setTimeout>;
};

const queues = new Map<string, Queue>();

function run(queue: Queue): Promise<void> {
  clearTimeout(queue.timer);
  if (queue.running) return queue.running;
  const save = queue.pending;
  if (!save) return Promise.resolve();
  queue.pending = undefined;
  queue.running = Promise.resolve()
    .then(save.write)
    .then(() => {
      if (!queue.pending) save.saved();
    })
    .catch((error: Error) => {
      if (!queue.pending) {
        queue.pending = save;
        save.failed(error);
      }
      throw error;
    })
    .finally(() => { queue.running = undefined; });
  return queue.running;
}

async function drain(queue: Queue) {
  while (queue.pending || queue.running) {
    await run(queue);
  }
}

export function scheduleDraft(key: string, save: Save, delay = 500) {
  const queue: Queue = queues.get(key) || {};
  queues.set(key, queue);
  queue.pending = save;
  clearTimeout(queue.timer);
  queue.timer = setTimeout(() => { void drain(queue).catch(() => undefined); }, delay);
}

export async function flushDrafts() {
  const results = await Promise.allSettled([...queues.values()].map(drain));
  const failed = results.find(result => result.status === "rejected");
  if (failed?.status === "rejected") throw failed.reason;
}

export async function discardDraft(key: string) {
  const queue = queues.get(key);
  if (!queue) return;
  clearTimeout(queue.timer);
  queue.pending = undefined;
  await queue.running?.catch(() => undefined);
  queue.pending = undefined;
}

declare global {
  interface Window {
    promsDraftClose?: () => string;
  }
}

let closeState = "";
window.promsDraftClose = () => {
  if (closeState === "saved" && [...queues.values()].some(q => q.pending || q.running))
    closeState = "";
  if (!closeState) {
    closeState = "saving";
    void flushDrafts().then(
      () => { closeState = "saved"; },
      () => { closeState = "failed"; },
    );
  }
  if (closeState === "failed") {
    closeState = "";
    return "failed";
  }
  return closeState;
};

window.addEventListener("beforeunload", (event) => {
  if ([...queues.values()].some(q => q.pending || q.running)) {
    event.preventDefault();
    event.returnValue = "";
  }
});
