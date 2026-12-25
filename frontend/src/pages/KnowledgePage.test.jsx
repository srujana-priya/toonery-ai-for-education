import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import KnowledgePage from "./KnowledgePage.jsx";

vi.mock("../hooks/useAuth.js", () => ({ useAuth: () => ({ student: { student_id: "STU_000001" } }) }));
vi.mock("../hooks/useKnowledge.js", () => ({ useKnowledge: vi.fn() }));
const graph = {
  nodes: [
    { node_id: "LES_000001", node_type: "LESSON", label: "Arrays", owner: "GLOBAL", level: null },
    { node_id: "CON_000001", node_type: "CONCEPT", label: "Array", description: "An ordered sequence.", difficulty: "FOUNDATIONAL", has_evidence: false, mastery_score: null, confidence_score: null, status: "NO_EVIDENCE", attempt_count: 0, correct_count: 0 },
    { node_id: "CON_000002", node_type: "CONCEPT", label: "Search", description: "Find data.", difficulty: "INTERMEDIATE", has_evidence: true, mastery_score: 0.2, confidence_score: 0.4, status: "WEAK", attempt_count: 2, correct_count: 0 },
  ],
  edges: [
    { edge_id: "lesson-concept:LES_000001:CON_000001", source: "LES_000001", target: "CON_000001", relationship_type: "TEACHES", strength: 1 },
    { edge_id: "REL_000001", source: "CON_000001", target: "CON_000002", relationship_type: "PREREQUISITE_OF", strength: 1 },
  ],
};

beforeEach(async () => {
  const { useKnowledge } = await import("../hooks/useKnowledge.js");
  useKnowledge.mockReturnValue({ graph, error: "", loading: false, refresh: vi.fn() });
});

function mount() { return render(<MemoryRouter><KnowledgePage /></MemoryRouter>); }

describe("KnowledgePage", () => {
  it("distinguishes no evidence from weak mastery and links global lessons", () => {
    mount();
    expect(screen.getByRole("heading", { name: "Knowledge graph" })).toBeInTheDocument();
    expect(screen.getByText("No assessment evidence yet")).toBeInTheDocument();
    expect(screen.getByText("Needs review")).toBeInTheDocument();
    expect(screen.getByText("20%")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Arrays" })).toHaveAttribute("href", "/app/lessons/LES_000001");
    expect(screen.getByText(/choose a level when starting an assessment/)).toBeInTheDocument();
    expect(screen.getByText(/Prerequisites: Array/)).toBeInTheDocument();
  });

  it("shows a useful empty state when there are no concept mappings", async () => {
    const { useKnowledge } = await import("../hooks/useKnowledge.js");
    useKnowledge.mockReturnValue({ graph: { nodes: [], edges: [] }, error: "", loading: false, refresh: vi.fn() });
    mount();
    expect(screen.getByText(/No concept links are available yet/)).toBeInTheDocument();
  });

  it("shows a retryable API error state", async () => {
    const { useKnowledge } = await import("../hooks/useKnowledge.js");
    useKnowledge.mockReturnValue({ graph: null, error: "Knowledge unavailable.", loading: false, refresh: vi.fn() });
    mount();
    expect(screen.getByRole("alert")).toHaveTextContent("Knowledge unavailable.");
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});
