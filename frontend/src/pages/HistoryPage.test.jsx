import { render, screen, fireEvent } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import HistoryPage from "./HistoryPage.jsx";

vi.mock("../api/historyApi.js", () => ({ historyApi: { getHistory: vi.fn() } }));
vi.mock("../hooks/useAuth.js", () => ({ useAuth: () => ({ student: { student_id: "STU_000001" } }) }));

beforeEach(() => vi.clearAllMocks());

describe("HistoryPage", () => {
  it("shows an empty history state", async () => {
    const { historyApi } = await import("../api/historyApi.js");
    historyApi.getHistory.mockResolvedValue({ events: [], pagination: { limit: 20, offset: 0, total: 0, has_more: false } });
    render(<MemoryRouter><HistoryPage /></MemoryRouter>);
    expect(await screen.findByText(/Your learning activity will appear here/)).toBeInTheDocument();
  });

  it("renders persisted outcomes and requests the next page", async () => {
    const { historyApi } = await import("../api/historyApi.js");
    historyApi.getHistory.mockResolvedValueOnce({ events: [{ history_id: "HIS_000001", activity_type: "ASSESSMENT_ATTEMPT_COMPLETED", entity_type: "ASSESSMENT_ATTEMPT", entity_id: "ATT_000001", details: { attempt_number: 1, score: 4, percentage: 80 }, created_at: "2026-10-29T10:00:00Z" }], pagination: { limit: 20, offset: 0, total: 21, has_more: true } })
      .mockResolvedValueOnce({ events: [], pagination: { limit: 20, offset: 20, total: 21, has_more: false } });
    render(<MemoryRouter><HistoryPage /></MemoryRouter>);
    expect(await screen.findByText("4 points · 80.0%")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Older" }));
    expect(historyApi.getHistory).toHaveBeenLastCalledWith("STU_000001", { limit: 20, offset: 20 });
  });

  it("shows a retryable API failure", async () => {
    const { historyApi } = await import("../api/historyApi.js");
    historyApi.getHistory.mockRejectedValue(new Error("History unavailable."));
    render(<MemoryRouter><HistoryPage /></MemoryRouter>);
    expect(await screen.findByRole("alert")).toHaveTextContent("History unavailable.");
  });
});
