import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { useClient } from "@/providers/ClientProvider";
import { readDream, type DreamNote, type DreamReport, type DreamReview } from "@/lib/dream";

export function DreamInspector() {
  const { t } = useTranslation();
  const { getToken, client, token, webuiCapabilities } = useClient();
  const supported = webuiCapabilities.includes("webui.flex-dream.v1");
  const [report, setReport] = useState<DreamReport | null>(null);
  const [selected, setSelected] = useState("");
  const [offset, setOffset] = useState(0);
  const [error, setError] = useState("");
  const [knn, setKnn] = useState(false);
  const [review, setReview] = useState<DreamReview | null>(null);
  const [note, setNote] = useState<DreamNote | null>(null);
  const detailSequence = useRef(0);
  const loadSequence = useRef(0);
  const load = useCallback(async (signal?: AbortSignal) => {
    if (!supported) return;
    const sequence = ++loadSequence.current;
    try {
      const value = await readDream<DreamReport>(getToken(), { batch_id: selected, offset: String(offset) }, signal);
      if (signal?.aborted || sequence !== loadSequence.current) return;
      setReport(value); setError("");
      // A fresh source check also retires any previously displayed raw detail.
      detailSequence.current += 1; setReview(null); setNote(null);
    } catch (reason) {
      if (signal?.aborted || sequence !== loadSequence.current) return;
      setReport(null); setReview(null); setNote(null);
      setError(reason instanceof Error ? reason.message : String(reason));
    }
  }, [getToken, selected, offset, supported]);
  useEffect(() => {
    const controller = new AbortController();
    setReport(null); setReview(null); setNote(null); setError("");
    void load(controller.signal);
    const timer = window.setInterval(() => { if (!document.hidden) void load(controller.signal); }, 10000);
    return () => { controller.abort(); window.clearInterval(timer); detailSequence.current += 1; loadSequence.current += 1; };
  }, [load, client, token]);
  const openNote = async (uid: string) => {
    const sequence = ++detailSequence.current;
    setReview(null); setNote(null);
    try {
      const value = await readDream<DreamNote>(getToken(), { uid, store_id: report?.store_id ?? "" });
      if (sequence === detailSequence.current) setNote(value);
    } catch (reason) { if (sequence === detailSequence.current) setError(String(reason)); }
  };
  const openReview = (value: DreamReview) => { detailSequence.current += 1; setNote(null); setReview(value); };
  const nodes = report?.nodes ?? [];
  const positions = new Map(nodes.map((node, index) => {
    const angle = index * Math.PI * 2 / Math.max(1, nodes.length) - Math.PI / 2;
    return [node.uid, { x: 240 + Math.cos(angle) * 165, y: 190 + Math.sin(angle) * 135 }];
  }));
  const batch = report?.batch;
  const label = (status: string) => t(`dream.${status}`, { defaultValue: status });
  return <section className="min-h-0 overflow-auto rounded-[20px] bg-card p-4" aria-label={t("dream.title")}>
    <div className="mb-3 flex items-center justify-between gap-2"><h3 className="font-medium">{t("dream.title")}</h3>
      <button disabled={!supported} className="rounded border px-3 py-1" onClick={() => void load()}>{t("dream.refresh")}</button></div>
    <p className="mb-3 text-xs text-muted-foreground">{t("dream.boundary")}</p>
    {error && <p role="alert">{error}</p>}
    {!supported && <p>{t("dream.unsupported")}</p>}
    {report && !report.enabled && <p>{t("dream.native")}</p>}
    {report?.enabled && <>
      <p className="mb-2 text-sm">{t("dream.pending")}: {report.pending} · {t("dream.cursor")}: {report.cursor}</p>
      {!report.scheduled && <p className="mb-2 text-xs">{t("dream.disabled")}</p>}
      <label className="flex items-center gap-2 text-sm">{t("dream.batch")}
        <select className="min-w-0 flex-1 rounded border bg-background p-1" value={selected || batch?.id || ""}
          onChange={(event) => { setSelected(event.target.value); setReview(null); setNote(null); }}>
          {(report.batches ?? []).map((item) => <option key={item.id} value={item.id}>{new Date(item.started_at * 1000).toLocaleString()} · {label(item.status)}</option>)}
        </select></label>
      <div className="my-2 flex gap-3 text-xs">
        <button disabled={!offset} onClick={() => { setOffset(Math.max(0, offset - 10)); setSelected(""); }}>{t("dream.newer")}</button>
        <button disabled={offset + 10 >= (report.total_batches ?? 0)} onClick={() => { setOffset(offset + 10); setSelected(""); }}>{t("dream.older")}</button>
      </div>
      {!batch && <p>{t("dream.empty")}</p>}
      {batch && <>
        <p className="break-all text-xs">{batch.id} · {label(batch.status)} · {t("dream.range")}: {batch.cursor_before} → {batch.cursor_after ?? batch.upper}</p>
        {batch.error && <p role="alert" className="my-2">{batch.error}</p>}
        {!!batch.unavailable_reviews && <p className="my-2 text-xs">{t("dream.unavailable")}: {batch.unavailable_reviews}</p>}
        {batch.status === "running" && <p className="my-2 text-xs">{t("dream.runningHint")}</p>}
        <dl className="my-3 grid grid-cols-2 gap-1 text-xs">
          {[["targets", batch.targets], ["pairs", batch.candidate_pairs], ["reviewed", batch.reviewed], ["related", batch.related],
            ["not_linked", batch.not_linked], ["evidence_limited", batch.evidence_limited], ["attempts", batch.attempts],
            ["calls", batch.model_calls], ["duration", batch.finished_at ? `${(batch.finished_at - batch.started_at).toFixed(1)}s` : null],
            ["usage", null]].map(([key, value]) => <div key={String(key)} className="flex justify-between gap-2"><dt>{t(`dream.${key}`)}</dt><dd>{value ?? t("dream.unknown")}</dd></div>)}
        </dl>
        <label className="text-xs"><input type="checkbox" checked={knn} onChange={(event) => setKnn(event.target.checked)} /> {t("dream.knn")}</label>
        <svg viewBox="0 0 480 380" className="w-full" role="group" aria-label={t("dream.graph")}>
          {(report.edges ?? []).filter((edge) => edge.origin === "dream" || knn).map((edge) => {
            const a = positions.get(edge.source), b = positions.get(edge.target);
            if (!a || !b) return null;
            const value = edge.review_index === null ? null : report.reviews?.[edge.review_index];
            return <g key={`${edge.origin}:${edge.source}:${edge.target}`}>
              <line x1={a.x} y1={a.y} x2={b.x} y2={b.y} stroke={edge.origin === "dream" ? "#f97316" : "#9ca3af"}
                strokeWidth={edge.origin === "dream" ? 3 : 1} strokeDasharray={edge.origin === "knn" ? "4 4" : undefined} />
              {value && <line x1={a.x} y1={a.y} x2={b.x} y2={b.y} stroke="transparent" strokeWidth={14}
                role="button" tabIndex={0} aria-label={`${edge.source} ↔ ${edge.target}`}
                onClick={() => openReview(value)} onKeyDown={(event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); openReview(value); } }} />}
            </g>;
          })}
          {nodes.map((item) => {
            const point = positions.get(item.uid)!;
            return <g key={item.uid} role="button" tabIndex={0} aria-label={`${item.uid}: ${item.short}`}
              onClick={() => void openNote(item.uid)} onKeyDown={(event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); void openNote(item.uid); } }}>
              <circle cx={point.x} cy={point.y} r={item.is_target ? 10 : 7} fill={item.is_target ? "#f97316" : "#9ca3af"} />
              <text x={point.x} y={point.y + 23} textAnchor="middle" fill="currentColor" fontSize="12">{item.uid}</text>
              <title>{item.short}</title></g>;
          })}
        </svg>
        <p className="mb-2 text-xs">{t("dream.legend")}</p>
        {report.truncated && <p className="text-xs">{t("dream.truncated")}</p>}
        <div className="space-y-2">{nodes.map((item) => <button key={item.uid} className="block w-full rounded border p-2 text-left text-xs"
          onClick={() => void openNote(item.uid)}>{item.uid} · {item.short}</button>)}</div>
        <h4 className="my-3 text-sm font-medium">{t("dream.reviews")}</h4>
        <p className="mb-2 text-xs text-muted-foreground">{t("dream.notReviewed")}</p>
        {(report.reviews ?? []).map((item, index) => <button key={index} className="mb-2 block w-full rounded border p-2 text-left text-xs"
          onClick={() => openReview(item)}>{item.source} ↔ {item.target} · {label(item.status)}</button>)}
        {review && <article className="my-3 rounded border p-3 text-sm"><h4>{review.source} ↔ {review.target} · {label(review.status)}</h4>
          <p className="my-2">{review.reason}</p><p className="text-xs text-muted-foreground">{t("dream.window")}</p>
          {review.evidence.map((piece, i) => <div key={i} className="my-2"><p className="text-xs">{piece.uid} · {piece.role} · #{piece.message_index} · {piece.field}[{piece.start}:{piece.end}]</p>
            <blockquote className="whitespace-pre-wrap break-words border-l-2 pl-2">{piece.text}</blockquote></div>)}</article>}
        {note && <article className="my-3 rounded border p-3 text-sm"><h4>{note.uid}</h4>
          {!note.available ? <p>{t("dream.unavailable")}</p> : <><p>{note.short}</p><p className="my-2 break-all text-xs">{note.source?.session} · {note.time} · {note.span}</p>
            <p className="text-xs text-muted-foreground">{t("dream.window")}</p>
            {note.pieces?.map((piece, i) => <pre key={i} className="my-2 whitespace-pre-wrap break-words text-xs">{`${piece.role} · #${piece.message_index} · ${piece.field}\n${piece.text}`}</pre>)}</>}</article>}
      </>}
    </>}
  </section>;
}
