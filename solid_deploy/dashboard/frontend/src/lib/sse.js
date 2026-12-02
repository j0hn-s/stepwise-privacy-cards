/**
 * SSE helper for the round-step streaming path.
 *
 * Usage:
 *
 *   const events = streamRound({ n_rounds: 2, ... });
 *   events.onMessage((step) => console.log(step));
 *   events.close();
 *
 * The browser's EventSource can't POST a body, so we POST via fetch
 * with Accept: text/event-stream and parse the stream by hand. This is
 * the FastAPI + sse-starlette canonical pattern.
 */

export function streamRound(config) {
  const controller = new AbortController();
  const listeners = [];
  const errorListeners = [];

  (async () => {
    try {
      const resp = await fetch('/api/round/run', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Accept': 'text/event-stream',
        },
        body: JSON.stringify(config),
        signal: controller.signal,
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}: ${await resp.text()}`);

      const reader = resp.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '';
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        const blocks = buffer.split('\n\n');
        buffer = blocks.pop() ?? '';
        for (const block of blocks) {
          const event = parseSseBlock(block);
          if (event) {
            for (const l of listeners) {
              try { l(event); } catch (e) { /* swallow */ }
            }
          }
        }
      }
    } catch (e) {
      for (const l of errorListeners) {
        try { l(e); } catch (_) {}
      }
    }
  })();

  return {
    onMessage(fn) { listeners.push(fn); },
    onError(fn) { errorListeners.push(fn); },
    close() { controller.abort(); },
  };
}

function parseSseBlock(block) {
  const lines = block.split('\n');
  let event = 'message';
  const data = [];
  for (const line of lines) {
    if (line.startsWith('event:')) event = line.slice(6).trim();
    else if (line.startsWith('data:')) data.push(line.slice(5).trim());
  }
  if (!data.length) return null;
  try {
    return { event, ...JSON.parse(data.join('\n')) };
  } catch {
    return { event, raw: data.join('\n') };
  }
}
