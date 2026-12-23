// @vitest-environment jsdom
import { act, render, renderHook, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ComponentMix } from "../src/components/charts";
import { DataTable, ErrorBox, FormDialog, Pager, RefSelect, usePage } from "../src/components/ui";
import { ApiError } from "../src/lib/api";
import { references } from "./render";

describe("ErrorBox", () => {
  it("explains a stale revision and lists field details", () => {
    render(
      <ErrorBox
        error={new ApiError("Refresh and retry.", 409, "STALE_REVISION", [{ field: "name", code: "too_long" }])}
      />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("Data has changed");
    expect(screen.getByRole("alert")).toHaveTextContent("name: Too Long");
  });

  it("shows other conflicts as they are", () => {
    render(<ErrorBox error={new ApiError("Same-date changes require a correction.", 409, "DATE_CONFLICT")} />);
    expect(screen.getByRole("alert")).toHaveTextContent("Same-date changes require a correction.");
    expect(screen.getByRole("alert")).not.toHaveTextContent("Data has changed");
  });
});

describe("FormDialog", () => {
  it("submits, and cancels with Escape unless it is saving", async () => {
    const onClose = vi.fn();
    const onSubmit = vi.fn((event) => event.preventDefault());
    const { rerender } = render(
      <FormDialog title="Rename" onClose={onClose} onSubmit={onSubmit}>
        <input aria-label="Name" />
      </FormDialog>,
    );
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(onSubmit).toHaveBeenCalledOnce();
    const dialog = screen.getByRole("dialog", { name: "Rename" });
    dialog.dispatchEvent(new Event("cancel", { cancelable: true }));
    expect(onClose).toHaveBeenCalledOnce();

    rerender(
      <FormDialog title="Rename" onClose={onClose} onSubmit={onSubmit} submitting>
        <input aria-label="Name" />
      </FormDialog>,
    );
    dialog.dispatchEvent(new Event("cancel", { cancelable: true }));
    expect(onClose).toHaveBeenCalledOnce();
    expect(screen.getByRole("button", { name: /Saving/ })).toBeDisabled();
  });
});

describe("tables", () => {
  it("shows an empty state and pages through results", async () => {
    const onPage = vi.fn();
    render(
      <>
        <DataTable rows={[]} columns={[{ id: "a", label: "A", cell: () => "" }]} emptyTitle="Nobody here" />
        <Pager data={{ items: [], total: 60, page: 2, page_size: 25 }} onPage={onPage} />
      </>,
    );
    expect(screen.getByText("Nobody here")).toBeInTheDocument();
    expect(screen.getByText("Showing 26–50 of 60")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Next page" }));
    expect(onPage).toHaveBeenCalledWith(3);
  });

  it("returns to the first page when the filters change", () => {
    const { result, rerender } = renderHook(({ key }) => usePage(key), { initialProps: { key: "a" } });
    act(() => result.current[1](4));
    expect(result.current[0]).toBe(4);
    rerender({ key: "b" });
    expect(result.current[0]).toBe(1);
  });
});

describe("RefSelect", () => {
  it("hides archived entries unless asked, but always shows the selected one", () => {
    const departments = references.departments;
    const { rerender } = render(<RefSelect aria-label="Department" items={departments} value="" onChange={() => {}} />);
    expect(screen.queryByRole("option", { name: /Legacy/ })).not.toBeInTheDocument();
    rerender(<RefSelect aria-label="Department" items={departments} value="old" onChange={() => {}} />);
    expect(screen.getByRole("option", { name: "Legacy · archived" })).toBeInTheDocument();
    rerender(<RefSelect aria-label="Department" items={departments} includeArchived value="" onChange={() => {}} />);
    expect(screen.getByRole("option", { name: "Legacy · archived" })).toBeInTheDocument();
  });
});

describe("ComponentMix", () => {
  it("splits total CTC into fixed and variable shares", () => {
    const total = (value: number) => ({ total: String(value), covered_headcount: 10 });
    render(
      <ComponentMix
        mix={{
          base_amount: total(700),
          fixed_allowance_amount: total(100),
          annual_variable: total(100),
          annual_employer_contributions: total(50),
          annual_benefits: total(50),
          annual_equity: total(0),
        }}
      />,
    );
    expect(screen.getByText("Fixed pay").nextElementSibling).toHaveTextContent("80%");
    expect(screen.getByText("Variable and equity").nextElementSibling).toHaveTextContent("10%");
    expect(screen.getByText("Base salary").closest(".band-item")).toHaveTextContent("(70%)");
  });

  it("asks for data when nothing is recorded", () => {
    render(<ComponentMix mix={{}} />);
    expect(screen.getByText("No compensation recorded")).toBeInTheDocument();
  });
});
