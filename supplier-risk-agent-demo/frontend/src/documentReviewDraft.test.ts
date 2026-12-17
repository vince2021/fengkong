import { describe, expect, it } from "vitest";
import { buildDocumentReviewDraft, documentReviewReadiness } from "./documentReviewDraft";
const defs = ["integrity", "entity_match", "validity", "completeness", "legibility"].map(key => ({ key, label: key }));
const pass = Object.fromEntries(defs.map(item => [item.key, "pass" as const]));
describe("explicit independent document review", () => {
  it("does not treat unanswered or cleared checks as passes", () => {
    for (const choices of [{}, { ...pass, integrity: "" as const }]) {
      expect(documentReviewReadiness(defs, choices, "本机合成核验意见").ready).toBe(false);
      expect(() => buildDocumentReviewDraft(defs, choices, "本机合成核验意见", "verify", 1)).toThrow();
    }
  });
  it("requires an independent comment even when all checks pass", () => {
    for (const comment of ["", "    ", "四个字", "x".repeat(1001)])
      expect(documentReviewReadiness(defs, pass, comment).ready).toBe(false);
  });
  it("allows adverse conclusions with all choices explicit and prevents verification", () => {
    for (const status of ["fail", "not_applicable"] as const) {
      const choices = { ...pass, legibility: status };
      expect(documentReviewReadiness(defs, choices, "仅本机合成演练")).toMatchObject({ ready: true, canVerify: false });
      expect(() => buildDocumentReviewDraft(defs, choices, "仅本机合成演练", "verify", 1)).toThrow();
      for (const decision of ["needs_supplement", "reject"] as const)
        expect(buildDocumentReviewDraft(defs, choices, "仅本机合成演练", decision, 1).checks.at(-1)?.status).toBe(status);
    }
  });
  it("rejects missing and duplicate definitions rather than vacuous success", () => {
    for (const definitions of [[], defs.slice(0, 4), [...defs, defs[0]]])
      expect(documentReviewReadiness(definitions, pass, "仅本机合成演练").ready).toBe(false);
  });
  it("retains the observed version and never mutates the caller's choices", () => {
    const choices = { ...pass };
    const result = buildDocumentReviewDraft(defs, choices, "  仅本机合成演练  ", "verify", 7);
    expect(result).toMatchObject({ expected_row_version: 7, comment: "仅本机合成演练", decision: "verify" });
    result.checks[0].status = "fail";
    expect(choices).toEqual(pass);
    for (const version of [0, -1, 1.5, NaN]) expect(() => buildDocumentReviewDraft(defs, pass, "仅本机合成演练", "verify", version)).toThrow();
  });
});
