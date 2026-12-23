import { describe, it, expect } from "vitest";
import {
  integer,
  money,
  monthsAgo,
  percent,
  percentChange,
  ratio,
  refName,
  signedRatio,
  yearAgo,
} from "../src/lib/format";
describe("compensation display", () => {
  it("distinguishes unknown amounts from known zero", () => {
    expect(money(null)).toBe("—");
    expect(money("0")).toBe("₹0");
    expect(integer(null)).toBe("—");
  });
  it("shows currency and cents", () => expect(money("123456.75")).toBe("₹1,23,456.75"));
  it("preserves calendar date boundaries", () => expect(monthsAgo("2026-01-31", 2)).toBe("2025-11-01"));
  it("compares the same calendar date and handles leap years", () => {
    expect(yearAgo("2026-12-22")).toBe("2025-12-22");
    expect(yearAgo("2024-02-29")).toBe("2023-02-28");
  });
  it("shows signed change only when a comparison is available", () => {
    expect(percentChange("110", "100")).toBe("+10%");
    expect(percentChange("95.5", "100")).toBe("-4.5%");
    expect(percentChange("100", "100")).toBe("0%");
    expect(percentChange("100", "0")).toBeNull();
    expect(percentChange(null, "100")).toBeNull();
  });
  it("formats ratios as percentages and leaves unknown ratios blank", () => {
    expect(ratio("0.5321")).toBe("53.2%");
    expect(ratio(0.876, 0)).toBe("88%");
    expect(ratio(null)).toBe("—");
    expect(ratio(Number.NaN)).toBe("—");
    expect(signedRatio("0.05")).toBe("+5%");
    expect(signedRatio(-0.021)).toBe("-2.1%");
    expect(signedRatio(undefined)).toBe("—");
  });
  it("shows unavailable reference and coverage explicitly", () => {
    expect(refName([], null)).toBe("Unassigned");
    expect(percent(0, 0)).toBe("—");
    expect(percent(7, 10)).toBe("70%");
  });
});
