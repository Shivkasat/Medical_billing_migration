/** Bound the entire read, including a response body that stops arriving. */
export async function readWithDeadline(input: RequestInfo | URL, init: RequestInit = {}, milliseconds = 30000, send: typeof fetch = fetch): Promise<{ response: Response; text: string }> {
  const controller = new AbortController();
  let timer: ReturnType<typeof setTimeout> | undefined;
  const deadline = new Promise<never>((_, reject) => {
    timer = setTimeout(() => {
      reject(new TypeError("The server took too long to respond. Retry after checking the connection."));
      controller.abort();
    }, milliseconds);
  });
  const read = async () => {
    const response = await send(input, { ...init, signal: controller.signal });
    return { response, text: await response.text() };
  };
  try {
    return await Promise.race([read(), deadline]);
  } finally {
    clearTimeout(timer);
  }
}
