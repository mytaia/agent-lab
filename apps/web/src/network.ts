export type Data = Record<string, any>;
export function auth() {
  return { Authorization: "Bearer " + sessionStorage.getItem("key") };
}
export async function api(path: string, data?: any) {
  const res = await fetch("/api/v1/" + path, {
    headers: {
      ...auth(),
      ...(data instanceof FormData
        ? {}
        : { "Content-Type": "application/json" }),
    },
    method: data === undefined ? "GET" : "POST",
    body: data instanceof FormData ? data : JSON.stringify(data),
  });
  if (res.status === 401) {
    sessionStorage.removeItem("key");
    throw Error("请检查访问密钥");
  }
  const value = await res.json();
  if (!res.ok)
    throw Error(
      typeof value.detail === "string"
        ? value.detail
        : JSON.stringify(value.detail),
    );
  return value;
}
export async function download(item: Data) {
  const r = await fetch(
    item.download_url || "/api/v1/files/" + item.file_id + "/download",
    { headers: auth() },
  );
  if (!r.ok) throw Error("下载失败");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(await r.blob());
  a.download = item.name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 10000);
}
export async function stream(
  id: string,
  signal: AbortSignal,
  onEvent: (e: Data) => void,
) {
  const res = await fetch("/api/v1/tasks/" + id + "/events", {
    headers: auth(),
    signal,
  });
  if (!res.ok || !res.body) throw Error("事件连接失败");
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  while (true) {
    const { done, value } = await reader.read();
    if (done) return;
    buffer += value;
    let frames = buffer.split("\n\n");
    buffer = frames.pop()!;
    for (const frame of frames) {
      const line = frame.split("\n").find((l) => l.startsWith("data: "));
      if (line) onEvent(JSON.parse(line.slice(6)));
    }
  }
}
