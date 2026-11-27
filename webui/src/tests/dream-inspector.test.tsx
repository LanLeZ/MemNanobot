import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { DreamInspector } from "@/components/thread/DreamInspector";
import type { DreamReport } from "@/lib/dream";

const client = {};
const getToken = () => "fixture-token";
let capabilities = ["webui.flex-dream.v1"];
vi.mock("@/providers/ClientProvider", () => ({ useClient: () => ({ client, getToken, token: "fixture-token", webuiCapabilities: capabilities }) }));
const evidence = (uid: string, text: string) => ({ uid, text, raw_hash: "hash", message_index: 0,
  field: "content", role: "user", start: 0, end: text.length });
const fixture: DreamReport = {
  schema_version: 1, enabled: true, scheduled: true, store_id: "profile-a", cursor: 2, pending: 0,
  batches: [{ id: "batch-a", status: "committed", upper: 2, cursor_before: -1, cursor_after: 2,
    candidate_pairs: 3, attempts: 1, error: null, started_at: 10, finished_at: 12, model_calls: 3 }],
  total_batches: 1, nodes: [
    { uid: "u0", short: "Atlas deployment", session: "a", time: "", is_target: true },
    { uid: "u1", short: "Atlas troubleshooting", session: "b", time: "", is_target: true },
    { uid: "u2", short: "Java interface", session: "c", time: "", is_target: true },
  ], edges: [{ source: "u0", target: "u1", origin: "dream", review_index: 0 },
    { source: "u0", target: "u2", origin: "knn", review_index: null }],
  reviews: [{ source: "u0", target: "u1", status: "related", reason: "Both discuss Atlas deployment",
    evidence: [evidence("u0", "Atlas port 9237"), evidence("u1", "Atlas diagnostic steps")], window_limited: true },
  { source: "u0", target: "u2", status: "not_linked", reason: "Different projects", evidence: [], window_limited: true }],
};
fixture.batch = { ...fixture.batches[0], targets: 3, reviewed: 3, related: 1, not_linked: 2, evidence_limited: 0 };

describe("Dream inspector", () => {
  beforeEach(() => {
    capabilities = ["webui.flex-dream.v1"];
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(fixture), { headers: { "Content-Type": "application/json" } })));
  });

  it("does not request reports from a host without the optional capability", () => {
    capabilities = [];
    render(<DreamInspector />);
    expect(screen.getByRole("button", { name: "Refresh" })).toBeDisabled();
    expect(fetch).not.toHaveBeenCalled();
  });

  it("shows a committed batch and opens both evidence excerpts from a graph edge", async () => {
    render(<DreamInspector />);
    await screen.findByText(/batch-a/);
    expect(screen.getByText(/Reviews do not change retrieval/)).toBeVisible();
    const edge = screen.getByRole("button", { name: "u0 ↔ u1" });
    fireEvent.keyDown(edge, { key: "Enter" });
    expect(screen.getByText("Both discuss Atlas deployment")).toBeVisible();
    expect(screen.getByText("Atlas port 9237")).toBeVisible();
    expect(screen.getByText("Atlas diagnostic steps")).toBeVisible();
    expect(screen.getByText(/Pairs outside the candidate set/)).toBeVisible();
    expect(fetch).toHaveBeenCalledWith(expect.stringContaining("/api/webui/dream"), expect.objectContaining({
      headers: { Authorization: "Bearer fixture-token" }, cache: "no-store",
    }));
  });

  it("uses scoped note IDs and masks a source that has become unavailable", async () => {
    render(<DreamInspector />);
    await screen.findByText(/batch-a/);
    vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify({ available: false, uid: "u0" })));
    fireEvent.click(screen.getByRole("button", { name: "u0: Atlas deployment" }));
    expect(await screen.findByText("Source unavailable")).toBeVisible();
    expect(fetch).toHaveBeenLastCalledWith(expect.stringContaining("store_id=profile-a"), expect.anything());
    expect(screen.queryByText("Atlas port 9237")).not.toBeInTheDocument();
  });

  it("clears old evidence on refresh and does not offer unfinished proposals as graph results", async () => {
    render(<DreamInspector />);
    fireEvent.click(await screen.findByRole("button", { name: "u0 ↔ u1" }));
    const failed = { ...fixture, batch: { ...fixture.batch, status: "failed", error: "Calculation failed" }, nodes: [], edges: [], reviews: [] };
    vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify(failed)));
    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    await waitFor(() => expect(screen.getByText("Calculation failed")).toBeVisible());
    expect(screen.queryByText("Atlas port 9237")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "u0 ↔ u1" })).not.toBeInTheDocument();
  });
});
