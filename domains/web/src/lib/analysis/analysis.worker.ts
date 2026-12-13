/** Runs the closure simulation off the page's thread. */
import { createHandler, type Envelope } from './messages.ts';

const handle = createHandler();
self.onmessage = (event: MessageEvent<Envelope>) => self.postMessage(handle(event.data));
