// @vitest-environment jsdom
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";
import type { Schema } from "../src/lib/api";
import { Analytics } from "../src/pages/Analytics";
import { references, renderPage, stubApi } from "./render";

it("uses the report filter when the previous pay structure country is excluded", async () => {
  const requests = stubApi(({ path, body }) => {
    if (path === "/reference-data") return references;
    if (path !== "/analytics/pay-structure") throw new Error(`Unexpected request ${path}`);
    const query = body as Schema["PayStructureQuery"];
    const countries = query.filters?.countries?.length ? query.filters.countries : ["IN", "US"];
    const country = query.country ?? countries[0];
    if (!countries.includes(country)) {
      return [422, { error: { message: "No employees with a salary in that country." } }];
    }
    return { country, countries, grades: [] };
  });
  const user = userEvent.setup();
  renderPage(<Analytics />, { path: "/analytics?view=structure", route: "/analytics" });

  const comparison = screen.getByRole("combobox", { name: "Pay structure country" });
  await user.selectOptions(comparison, await within(comparison).findByRole("option", { name: "United States" }));
  await screen.findByRole("heading", { name: "Grade details" });
  expect(comparison).toHaveValue("US");

  await user.selectOptions(screen.getByRole("combobox", { name: /^Country$/ }), "IN");
  await screen.findByRole("heading", { name: "Grade details" });
  expect(comparison).toHaveValue("IN");
  expect(requests.at(-1)?.body).toMatchObject({ country: null, filters: { countries: ["IN"] } });
});
