import { useEffect, useRef, useState } from "react";
import { Button } from "antd";
import { AudioOutlined } from "@ant-design/icons";
import { auth } from "./network";

async function toWav(blob: Blob) {
  const decoder = new OfflineAudioContext(1, 1, 24000);
  const decoded = await decoder.decodeAudioData(await blob.arrayBuffer());
  const samples = decoded.getChannelData(0);
  const buffer = new ArrayBuffer(44 + samples.length * 2);
  const data = new DataView(buffer);
  for (const [offset, tag] of [
    [0, "RIFF"],
    [8, "WAVEfmt "],
    [36, "data"],
  ] as const)
    for (let i = 0; i < tag.length; i++)
      data.setUint8(offset + i, tag.charCodeAt(i));
  data.setUint32(4, buffer.byteLength - 8, true);
  data.setUint32(16, 16, true);
  data.setUint16(20, 1, true);
  data.setUint16(22, 1, true);
  data.setUint32(24, 24000, true);
  data.setUint32(28, 48000, true);
  data.setUint16(32, 2, true);
  data.setUint16(34, 16, true);
  data.setUint32(40, samples.length * 2, true);
  samples.forEach((v, i) =>
    data.setInt16(44 + i * 2, Math.max(-1, Math.min(1, v)) * 32767, true),
  );
  return new File([buffer], "语音输入.wav", { type: "audio/wav" });
}

export function Recorder({
  receive,
  fail,
}: {
  receive: (file: File) => Promise<void>;
  fail: (e: Error) => void;
}) {
  const [state, set] = useState("录音");
  const rec = useRef<MediaRecorder | undefined>(undefined);
  const live = useRef(true);
  const timer = useRef<number>(0);
  useEffect(() => {
    live.current = true;
    return () => {
      live.current = false;
      clearTimeout(timer.current);
      rec.current?.stream.getTracks().forEach((t) => t.stop());
    };
  }, []);
  async function toggle() {
    if (rec.current?.state === "recording") {
      rec.current.stop();
      return;
    }
    let input: MediaStream | undefined;
    try {
      set("请求麦克风");
      input = await navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1 },
      });
      if (!live.current) {
        input.getTracks().forEach((t) => t.stop());
        return;
      }
      const recorder = new MediaRecorder(input);
      rec.current = recorder;
      const parts: Blob[] = [];
      recorder.ondataavailable = (e) => parts.push(e.data);
      recorder.onstop = async () => {
        clearTimeout(timer.current);
        recorder.stream.getTracks().forEach((t) => t.stop());
        if (!live.current) return;
        set("转换中");
        try {
          const file = await toWav(new Blob(parts));
          if (live.current) await receive(file);
        } catch {
          fail(new Error("录音转换或上传失败"));
        } finally {
          set("录音");
        }
      };
      recorder.start();
      set("结束录音");
      timer.current = window.setTimeout(() => {
        if (recorder.state === "recording") recorder.stop();
      }, 60000);
    } catch {
      input?.getTracks().forEach((t) => t.stop());
      set("录音");
      fail(new Error("无法启用麦克风，请检查权限或上传 WAV 文件"));
    }
  }
  return (
    <Button
      danger={state === "结束录音"}
      disabled={!state.endsWith("录音")}
      icon={<AudioOutlined aria-hidden />}
      onClick={toggle}
    >
      {state}
    </Button>
  );
}

export function VoicePlayer({ id }: { id: string }) {
  const [src, set] = useState("");
  const [error, failed] = useState(false);
  useEffect(() => {
    const ctrl = new AbortController();
    let url = "";
    fetch("/api/v1/artifacts/" + encodeURIComponent(id) + "/download", {
      headers: auth(),
      signal: ctrl.signal,
    })
      .then(async (response) => {
        if (!response.ok) throw Error();
        const bytes = await response.arrayBuffer();
        if (ctrl.signal.aborted) return;
        url = URL.createObjectURL(new Blob([bytes], { type: "audio/wav" }));
        set(url);
      })
      .catch(() => {
        if (!ctrl.signal.aborted) failed(true);
      });
    return () => {
      ctrl.abort();
      if (url) URL.revokeObjectURL(url);
    };
  }, [id]);
  return error ? (
    <small>语音加载失败</small>
  ) : src ? (
    <audio controls src={src} style={{ maxWidth: "100%", display: "block" }} />
  ) : null;
}
