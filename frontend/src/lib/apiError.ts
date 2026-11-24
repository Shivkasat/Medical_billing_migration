export class ApiError extends Error {
  status: number;
  /** Parsed JSON body of a failed answer, when there was one (see uploadFile). */
  body?: unknown;
  /** Machine-readable reason some endpoints add next to `error` (S4c: "busy", "unknown_outcome"). */
  code?: string;
  constructor(message: string, status: number, code?: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}
