import { readFile } from "node:fs/promises";
import { test, expect } from "@playwright/test";

type Documentation = {
  lastUpdated: string;
  version: { tag?: string; ref?: string; label: string };
  pages: { slug: string }[];
};

const releases = "https://github.com/pubky/paykit-rs/releases";
const pubky = "https://pubky.org/";

for (const [device, width, sidebar] of [["desktop", 1440, "#nd-sidebar"], ["phone", 375, "#nd-sidebar-mobile"]] as const) {
  test(`native ${device} sidebar footer shows coverage and Pubky credit once`, async ({ page, request }) => {
    test.setTimeout(90_000);
    const rows: { route: string; documentation: Documentation }[] = [];
    for (const version of ["released", "coming-soon"]) {
      const documentation: Documentation = JSON.parse(await readFile(`content/docs/${version}.json`, "utf8"));
      expect(documentation.lastUpdated, `${version} must have a persisted date`).toMatch(/^\d{4}-\d{2}-\d{2}$/);
      for (const entry of documentation.pages) rows.push({ route: `/docs/${version}/${entry.slug}`, documentation });
      if (version === "coming-soon") rows.push({ route: "/docs", documentation });
    }
    expect(rows).toHaveLength(17);
    const pubkyRequests: string[] = [];
    page.on("request", (req) => { if (new URL(req.url()).hostname === "pubky.org") pubkyRequests.push(req.url()); });
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.setViewportSize({ width, height: 812 });
    for (const { route, documentation } of rows) {
      const covered = documentation.version.tag ?? documentation.version.ref ?? documentation.version.label;
      const date = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" })
        .format(new Date(`${documentation.lastUpdated}T00:00:00Z`));
      expect((await page.goto(route))?.status()).toBe(200);
      const article = page.getByRole("article");
      await expect(article).not.toContainText(/Covers Paykit|Last updated:|powered by pubky\.org/);
      await expect(article.getByRole("navigation", { name: "Page sources" })).toBeVisible();
      await expect(article.getByRole("link", { name: "Back to top" })).toHaveAttribute("href", "#docs-content");
      await expect(article.getByRole("link", { name: "llms.txt", exact: true })).toHaveAttribute("href", "/llms.txt");
      const gap = await article.getByRole("link", { name: "Back to top" }).evaluate((back) => {
        const label = [...back.childNodes].find((node) => node.nodeType === Node.TEXT_NODE && node.textContent?.includes("Back to top"));
        const arrow = back.querySelector('[aria-hidden="true"]');
        const next = back.nextElementSibling;
        if (!label || !arrow || next?.getAttribute("href") !== "/llms.txt") throw new Error("Missing adjacent footer actions");
        const text = document.createRange();
        text.selectNodeContents(label);
        const words = text.getBoundingClientRect();
        const icon = arrow.getBoundingClientRect();
        const llms = next.getBoundingClientRect();
        return {
          sameRow: llms.top <= icon.top && llms.bottom >= icon.bottom,
          wordsToArrow: icon.left - words.right,
          arrowToLlms: llms.left - icon.right,
        };
      });
      expect(gap.sameRow, `${route}: both footer links fit on the same row at ${width}px`).toBe(true);
      expect(gap.arrowToLlms).toBeGreaterThanOrEqual(24);
      expect(gap.wordsToArrow).toBeLessThan(gap.arrowToLlms);
      const footerId = "docs-sidebar-footer";
      if (device === "phone") {
        await expect(page.locator("#nd-sidebar")).toBeHidden();
        await expect(page.getByTestId(footerId).filter({ visible: true })).toHaveCount(0);
        await page.getByRole("button", { name: "Open Sidebar", exact: true }).click();
        await expect(page.locator(sidebar)).toHaveAttribute("data-state", "open");
      } else {
        await expect(page.locator("#nd-sidebar-mobile")).toBeHidden();
      }
      const footer = page.locator(sidebar).getByTestId(footerId);
      const metadata = footer.getByTestId("docs-footer-metadata");
      const credit = footer.locator('[data-testid="docs-footer-metadata"] + p');
      await expect(page.getByTestId(footerId).filter({ visible: true })).toHaveCount(1);
      await expect(page.getByTestId("docs-footer-metadata").filter({ visible: true })).toHaveCount(1);
      await expect(metadata).toHaveText(`Covers Paykit ${covered} Last updated: ${date}`, { useInnerText: true });
      const releaseLink = metadata.getByRole("link", { name: covered, exact: true });
      await expect(releaseLink).toHaveAttribute("href", releases);
      await expect(releaseLink).toHaveCSS("text-decoration-line", "underline");
      await expect(metadata.locator("time")).toHaveAttribute("datetime", documentation.lastUpdated);
      await expect(metadata.locator("br")).toHaveCount(1);
      expect(await metadata.evaluate((p) => {
        const covered = p.querySelector("a")?.getBoundingClientRect();
        const date = p.querySelector("time")?.getBoundingClientRect();
        return !!covered && !!date && date.top >= covered.bottom;
      }), `${route}: date renders on its own line at ${width}px`).toBe(true);
      await expect(credit).toHaveText("powered by pubky.org");
      const creditLink = credit.getByRole("link", { name: "pubky.org", exact: true });
      await expect(creditLink).toHaveAttribute("href", pubky);
      await expect(creditLink).toHaveCSS("text-decoration-line", "underline");
      await expect(footer).toBeInViewport({ ratio: 1 });
      expect(await footer.evaluate((element) => {
        const slot = element.parentElement!;
        const sidebar = slot.parentElement!;
        const box = sidebar.getBoundingClientRect();
        const bounds = element.getBoundingClientRect();
        const [metadata, credit] = Array.from(element.children, (child) => child.getBoundingClientRect());
        return slot === sidebar.lastElementChild && bounds.left >= box.left && bounds.right <= box.right
          && box.bottom - bounds.bottom >= 0 && box.bottom - bounds.bottom <= 24
          && metadata.bottom <= credit.top && element.scrollWidth <= element.clientWidth;
      }), `${route}: footer stays below the ${device} menu, within its bounds`).toBe(true);
      await expect(page.locator('link[href^="https://pubky.org"]')).toHaveCount(0);

      if (device === "desktop") {
        const legacy = await request.get(`${route}/markdown`);
        const alias = await request.get(`${route}/index.md`);
        expect(legacy.status()).toBe(200);
        expect(alias.status()).toBe(200);
        const bytes = await legacy.body();
        expect(await alias.body()).toEqual(bytes);
        expect(bytes.toString("utf8")).toContain(`Covers Paykit [${covered}](<${releases}>) · Last updated: ${date}`);
        expect(bytes.toString("utf8")).not.toContain("powered by [pubky.org]");
      }
    }
    expect(pubkyRequests, "the credit link must not make a request before activation").toEqual([]);
    await page.goto("/");
    await expect(page.getByTestId("docs-sidebar-footer")).toHaveCount(0);
    await expect(page.getByTestId("docs-footer-metadata")).toHaveCount(0);
    await expect(page.getByText(/Covers Paykit|Last updated:|powered by pubky\.org/)).toHaveCount(0);
  });
}
