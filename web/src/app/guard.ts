/* ---------- session guard ----------
   Requests keep running while the learner switches chats, starts a new topic or deletes the chat on screen. Async work takes
   a guard when it starts and checks it after every await, so a late answer is dropped instead of being written into
   whatever chat is on screen by then (node and message ids repeat across chats, so it would land on the wrong level). */
import {useStore} from "../store/store";

let epoch = 0;

/** Called whenever the chat on screen is left: a new topic or experiment, another chat opened, New topic, delete. */
export function newEpoch() { epoch++; }

/** Take it at the start of async work; the check turns false once the learner has left that chat. */
export function alive(): () => boolean {
  const e = epoch, sid = useStore.getState().sessionId;
  return () => e === epoch && useStore.getState().sessionId === sid;
}
