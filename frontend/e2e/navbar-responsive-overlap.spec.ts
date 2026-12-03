import { expect, test } from "@playwright/test";

test("navbar Report Incident, notification bell, and account block do not overlap at 1024px or 1280px", async ({
  page,
  baseURL,
}) => {
  const url = baseURL ?? "http://localhost:3000";
  await page.context().addCookies([
    { name: "session_token", value: "e2e-citizen", url },
    { name: "drch_session", value: "1", url },
  ]);
  await page.route("**/api/session", (route) =>
    route.fulfill({
      json: {
        authenticated: true,
        dm: false,
        citizen: true,
        role: "NORMAL_USER",
        name: "Tanishq Shah",
        email: "tanishq.disaster.response@example.in",
      },
    }),
  );
  await page.route("**/api/citizen/me/notifications**", (route) =>
    route.fulfill({ json: { items: [], unread_count: 0 } }),
  );
  await page.route("**/api/v1/public/incidents**", (route) => route.fulfill({ json: [] }));
  await page.route("**/api/v1/public/alerts**", (route) => route.fulfill({ json: [] }));

  for (const width of [1024, 1280]) {
    await page.setViewportSize({ width, height: 800 });
    await page.goto("/about");

    const reportBox = await page.getByRole("link", { name: /Report/i }).first().boundingBox();
    const bellBox = await page.getByRole("button", { name: /Notifications/i }).boundingBox();

    expect(reportBox).not.toBeNull();
    expect(bellBox).not.toBeNull();

    if (reportBox && bellBox) {
      expect(reportBox.x + reportBox.width).toBeLessThanOrEqual(bellBox.x + 1);
    }

    if (width >= 1024) {
      const signOutBox = await page.getByRole("button", { name: /Sign out/i }).boundingBox();
      expect(signOutBox).not.toBeNull();
      if (bellBox && signOutBox) {
        expect(bellBox.x + bellBox.width).toBeLessThanOrEqual(signOutBox.x + 1);
      }
    }
  }
});
