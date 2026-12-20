import { readWithDeadline } from "./readDeadline.ts";
// S4b: the impure part of the connection monitor (timers, fetch). One instance per page, created lazily so the cloud bundle never contains it.
import { initialConn, nextDelayMs, step, type Conn, type Identity } from "./connection.ts";

/** "absent" = this server is not a LAN server (single PC, cloud): the monitor stays off and everything behaves as before. */
export type ProbeResult = Identity | "absent" | null; // null = no answer

export interface MonitorDeps {
  probe: () => Promise<ProbeResult>;
  now: () => number;
  setTimer: (fn: () => void, ms: number) => unknown;
  clearTimer: (t: unknown) => void;
}

export class LanMonitor {
  private conn: Conn = initialConn;
  private active: boolean | null = null; // null = not known yet
  private timer: unknown = null;
  private listeners = new Set<() => void>();
  private running = false;
  private d: MonitorDeps;
  constructor(d: MonitorDeps) {
    this.d = d;
  }

  getConn = (): Conn => this.conn;
  isActive = (): boolean => this.active === true;
  subscribe = (fn: () => void): (() => void) => {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  };

  start(): void {
    if (this.running) return;
    this.running = true;
    void this.tick();
  }

  stop(): void {
    this.running = false;
    if (this.timer !== null) this.d.clearTimer(this.timer);
    this.timer = null;
  }

  /** A request failed: that is evidence, so count it now and look again soon. */
  reportFailure(): void {
    if (this.active !== true) return;
    this.apply(step(this.conn, { type: "fail", now: this.d.now() }));
    this.schedule(0);
  }

  /** The browser says the network came back, or the window became visible again: check right away. */
  nudge(): void {
    if (this.running) this.schedule(0);
  }

  private apply(next: Conn): void {
    if (next === this.conn) return;
    this.conn = next;
    this.listeners.forEach((l) => l());
  }

  private schedule(ms: number): void {
    if (!this.running) return;
    if (this.timer !== null) this.d.clearTimer(this.timer);
    this.timer = this.d.setTimer(() => void this.tick(), ms);
  }

  private async tick(): Promise<void> {
    if (!this.running) return;
    let r: ProbeResult;
    try {
      r = await this.d.probe();
    } catch {
      r = null;
    }
    if (!this.running) return;
    if (r === "absent") {
      this.active = false;
      this.stop();
      return;
    }
    if (r !== null) this.active = true;
    if (this.active === true) {
      this.apply(r === null ? step(this.conn, { type: "fail", now: this.d.now() }) : step(this.conn, { type: "ok", identity: r, now: this.d.now() }));
      this.schedule(nextDelayMs(this.conn));
    } else {
      this.schedule(3000); // not known to be a LAN server yet and no answer: ask again quietly, show nothing
    }
  }
}

let instance: LanMonitor | null = null;

export function getLanMonitor(): LanMonitor {
  if (instance) return instance;
  instance = new LanMonitor({
    probe: async (): Promise<ProbeResult> => {
      let res: Response;
      let text: string;
      try {
        ({ response: res, text } = await readWithDeadline("/api/lan/identity", { cache: "no-store", credentials: "include" }, 8000));
      } catch {
        return null;
      }
      if (res.status === 404) return "absent";
      if (!res.ok) return null;
      try {
        const j = JSON.parse(text);
        if (j && j.mode === "lan_server" && typeof j.api_version === "number") return { api_version: j.api_version, app_version: j.app_version ?? null };
      } catch {
        /* not JSON: a proxy page */
      }
      return "absent";
    },
    now: () => Date.now(),
    setTimer: (fn, ms) => setTimeout(fn, ms),
    clearTimer: (t) => clearTimeout(t as ReturnType<typeof setTimeout>),
  });
  return instance;
}
