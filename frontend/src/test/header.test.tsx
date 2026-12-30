/**
 * Plan 008, branch 2: the header must fit a 390 px phone.
 * jsdom has no layout, so widths are checked in Chrome (see changes.md). This test keeps the
 * small-screen classes from being removed by accident, and checks icon-only links stay named.
 */
import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import AppLayout from "@/components/AppLayout";

function renderHeader() {
  return render(<MemoryRouter><AppLayout /></MemoryRouter>);
}

describe("header on small screens", () => {
  it("hides the brand text below 640 px (logo icon stays)", () => {
    renderHeader();
    const brand = screen.getByTestId("brand-text");
    expect(brand).toHaveClass("hidden", "sm:block");
    expect(screen.getByRole("link", { name: "AquaField home" })).toBeInTheDocument();
  });

  it("shows tab labels only on wide screens (1024 px and up)", () => {
    renderHeader();
    const labels = screen.getAllByTestId("tab-label");
    expect(labels).toHaveLength(4);
    labels.forEach((l) => expect(l).toHaveClass("hidden", "lg:inline"));
  });

  it("icon-only tabs and the sign-in button still have names for screen readers", () => {
    renderHeader();
    for (const name of ["Overview", "Dashboard", "Estimator", "Alerts"]) {
      expect(screen.getByRole("link", { name })).toBeInTheDocument();
    }
    expect(screen.getByRole("button", { name: "Sign in" })).toBeInTheDocument();
  });
});
