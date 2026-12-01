import { readFile } from "node:fs/promises";
import path from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { test, expect, type Locator, type Page } from "@playwright/test";
import { marked } from "marked";

type Version = "released" | "coming-soon";
type PageData = {
  slug: string;
  title: string;
  description: string;
  group: string;
  kind: "explanation" | "tutorial" | "reference";
  sections: {
    id: string;
    title: string;
    paragraphs?: string[];
    list?: string[];
    code?: { language: string; code: string; caption?: string }[];
    diagram?: { id: string; caption: string; alt: string };
  }[];
  sourceLinks: { label: string; href: string }[];
};
type Documentation = {
  lastUpdated: string;
  version: { label: string; commit: string; tag?: string; ref?: string; sourceUrl: string; readiness: { status: string; notice: string; sourceUrl: string } };
  pages: PageData[];
};
const versions: Version[] = ["released", "coming-soon"];
const slugs = ["overview", "components", "flows", "boundaries", "wallets", "point-of-sale", "glossary", "resources"];
const warning = "Selected source snapshot—check its ref and commit before integrating.";
const documentPath = (version: Version, slug: string) => `/docs/${version}/${slug}`;
const readDocumentation = async (version: Version): Promise<Documentation> =>
  JSON.parse(await readFile(path.join(process.cwd(), "content", "docs", `${version}.json`), "utf8"));
const plainText = (text: string) => text.replace(/`([^`]+)`/g, "$1");

function sidebar(page: Page) {
  return page.locator("#nd-sidebar, #nd-sidebar-mobile").filter({ visible: true });
}

async function expectNoOverflow(page: Page) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
    `document must fit ${page.viewportSize()?.width}px`).toBe(true);
  for (const code of await page.locator("pre").all()) {
    const dimensions = await code.evaluate((element) => {
      const bounds = element.getBoundingClientRect();
      return { left: bounds.left, right: bounds.right, viewport: innerWidth,
        overflow: getComputedStyle(element).overflowX };
    });
    expect(dimensions.left).toBeGreaterThanOrEqual(0);
    expect(dimensions.right).toBeLessThanOrEqual(dimensions.viewport);
    expect(["auto", "scroll"]).toContain(dimensions.overflow);
    await expect(code).toHaveAttribute("tabindex", "0");
    await expect(code).toHaveAccessibleName(/code/i);
  }
}

test("docs uses one native Fumadocs layout and one reading landmark", async ({ page }) => {
  await page.goto("/docs");
  await expect(page.locator("#nd-docs-layout")).toHaveCount(1, { timeout: 2500 });
  await expect(page.getByRole("main")).toHaveCount(1);
  await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
  await expect(page.locator("#nd-sidebar")).toBeVisible();
  await expect(page.locator("#nd-toc")).toBeVisible();
  await expect(page.getByRole("link", { name: "View as Markdown" })).toHaveAttribute("href", "/docs/markdown");
  await expect(sidebar(page).locator('a[aria-current="page"]')).toHaveAttribute("href", "/docs");
});

for (const [route, track, slug] of [
  ["/docs", "coming-soon", "overview"],
  ["/docs/coming-soon/wallets", "coming-soon", "wallets"],
  ["/docs/released/overview", "released", "overview"],
] as const) {
  test(`${route} keeps the Markdown link beside the eyebrow and shortens it only when needed`, async ({ page }) => {
    const { group } = (await readDocumentation(track)).pages.find((entry) => entry.slug === slug)!;
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto(route);
    await page.evaluate(() => document.fonts.ready.then(() => undefined));
    const article = page.getByRole("article");
    const title = article.getByRole("heading", { level: 1 });
    const eyebrow = article.getByText(group, { exact: true });
    const href = `${route}/markdown`;
    const action = article.locator(`a[href="${href}"]`);
    await expect(action).toHaveCount(1);

    async function expectRow(label: string) {
      await expect(action).toHaveAccessibleName(label);
      await expect(action).toHaveText(label);
      const [left, right, heading] = await Promise.all([eyebrow.boundingBox(), action.boundingBox(), title.boundingBox()]);
      expect(left).not.toBeNull();
      expect(right).not.toBeNull();
      expect(heading).not.toBeNull();
      expect(Math.abs(left!.y + left!.height / 2 - (right!.y + right!.height / 2))).toBeLessThan(1);
      expect(right!.x - (left!.x + left!.width)).toBeGreaterThanOrEqual(15);
      expect(Math.abs(right!.x + right!.width - (heading!.x + heading!.width))).toBeLessThan(1);
      expect(right!.y + right!.height).toBeLessThanOrEqual(heading!.y);
    }

    await expectRow("View as Markdown");
    // Constrain the actual article header without changing the viewport breakpoint.
    const header = title.locator("..");
    await header.evaluate((element) => { element.style.width = "210px"; });
    await expectRow("Markdown");
    await header.evaluate((element) => { element.style.removeProperty("width"); });
    await expectRow("View as Markdown");
    await page.setViewportSize({ width: 260, height: 720 });
    await expectRow("Markdown");
    const markdown = await page.request.get(href);
    expect(markdown.ok()).toBe(true);
    expect(markdown.headers()["content-type"]).toContain("text/markdown");
  });
}

test("docs entry serves the selected-source overview", async ({ request }) => {
  const response = await request.get("/docs");
  expect(response.status(), "the documentation entry point must exist").toBe(200);
  expect(await response.text()).toContain('data-doc-version="coming-soon"');
});

test("docs entry renders the selected-source overview rather than a version chooser", async ({ page }) => {
  const documentation = await readDocumentation("coming-soon");
  const overview = documentation.pages.find((entry) => entry.slug === "overview")!;
  await page.goto("/docs");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(overview.title);
  await expect(page.getByTestId("docs-version-marker")).toHaveCount(0);
  await expect(page.locator('aside[aria-label="Documentation source"]')).toHaveCount(0);
  await expect(page.getByRole("link", { name: "View exact source", exact: true })).toHaveCount(0);
  await expect(page.locator(`a[href="${documentation.version.sourceUrl}"]`)).toHaveCount(0);
  const covered = documentation.version.tag ?? documentation.version.ref ?? documentation.version.label;
  const date = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" })
    .format(new Date(`${documentation.lastUpdated}T00:00:00Z`));
  const footer = sidebar(page).getByTestId("docs-footer-metadata");
  await expect(footer).toHaveText(`Covers Paykit ${covered} Last updated: ${date}`, { useInnerText: true });
  await expect(footer.locator("time")).toHaveAttribute("datetime", documentation.lastUpdated);
  const sources = page.getByRole("navigation", { name: "Page sources", exact: true });
  expect(overview.sourceLinks.length).toBeGreaterThan(0);
  for (const source of overview.sourceLinks) {
    await expect(sources.getByRole("link", { name: source.label, exact: true })).toHaveAttribute("href", source.href);
  }
  await expect(page.getByText(warning, { exact: true })).toHaveCount(0);
});

for (const version of versions) {
  for (const slug of slugs) {
    test(`${version}/${slug}: content, provenance, navigation, metadata and accessible responsive layout`, async ({ page }) => {
      const documentation = await readDocumentation(version);
      const entry = documentation.pages.find((item) => item.slug === slug)!;
      expect(entry, "every required page must come from generated documentation").toBeTruthy();
      const route = documentPath(version, slug);
      const errors: string[] = [];
      page.on("pageerror", (error) => errors.push(error.message));
      await page.emulateMedia({ reducedMotion: "reduce" });
      await page.setViewportSize({ width: 1440, height: 1000 });
      const response = await page.goto(route);
      expect(response?.status()).toBe(200);
      await expect(page.getByRole("article")).toHaveAttribute("data-doc-version", version);
      await expect(page.getByRole("heading", { level: 1 })).toHaveText(entry.title);
      await expect(page.getByTestId("docs-description")).toHaveText(plainText(entry.description));
      await expect(page.getByTestId("docs-page-kind")).toHaveText(entry.kind === "tutorial" ? "Integration tutorial" : entry.kind === "reference" ? "Reference" : "Explanation");
      if (["wallets", "point-of-sale"].includes(slug)) expect(entry.kind).toBe("tutorial");
      const navigation = sidebar(page);
      for (const group of ["Understand Paykit", "Integrate Paykit", "Reference"]) {
        await expect(navigation.getByRole("button", { name: group, exact: true })).toBeVisible();
      }
      await expect(navigation.getByRole("link", { name: entry.title, exact: true })).toHaveAttribute("aria-current", "page");
      await expect(page.getByTestId("docs-version-marker")).toHaveCount(0);
      await expect(page.locator('aside[aria-label="Documentation source"]')).toHaveCount(0);
      await expect(page.getByRole("link", { name: "View exact source", exact: true })).toHaveCount(0);
      await expect(page.locator(`a[href="${documentation.version.sourceUrl}"]`)).toHaveCount(0);
      const covered = documentation.version.tag ?? documentation.version.ref ?? documentation.version.label;
      const date = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" })
        .format(new Date(`${documentation.lastUpdated}T00:00:00Z`));
      const footer = sidebar(page).getByTestId("docs-footer-metadata");
      await expect(footer).toHaveText(`Covers Paykit ${covered} Last updated: ${date}`, { useInnerText: true });
      await expect(footer.locator("time")).toHaveAttribute("datetime", documentation.lastUpdated);
      expect(documentation.version.commit).toMatch(/^[a-f0-9]{40}$/);
      if (version === "released") expect(documentation.version.tag, "released docs identify the exact release tag").toBeTruthy();
      expect(new URL(documentation.version.sourceUrl).protocol).toBe("https:");
      expect(documentation.version.sourceUrl).toContain(documentation.version.commit);
      await expect(page.getByRole("note", { name: "Selected source version" })).toHaveCount(0);
      await expect(page.getByText(warning, { exact: true })).toHaveCount(0);
      const readiness = documentation.version.readiness;
      const readinessNotice = page.getByTestId("readiness-notice");
      await expect(readinessNotice).toHaveCount(0);
      await expect(page.getByText(readiness.notice, { exact: true })).toHaveCount(0);
      expect(readiness.sourceUrl).toContain(documentation.version.commit);
      if (readiness.status === "experimental") expect(readiness.notice.toLowerCase()).toContain("not for production");
      else {
        expect(readiness.status).toBe("unassessed");
        expect(readiness.notice).toContain("does not establish production readiness");
      }
      for (const section of entry.sections) {
        await expect(page.locator(`[id="${section.id}"]`).getByRole("heading", { level: 2 })).toContainText(section.title);
        for (const paragraph of section.paragraphs ?? []) {
          await expect(page.getByRole("article")).toContainText(plainText(paragraph));
        }
        for (const item of section.list ?? []) await expect(page.getByRole("article")).toContainText(plainText(item));
        const sectionCode = page.locator(`[id="${section.id}"] pre code`);
        await expect(sectionCode).toHaveCount(section.code?.length ?? 0);
        for (const [index, code] of (section.code ?? []).entries()) {
          expect(await sectionCode.nth(index).textContent()).toBe(code.code);
        }
        if (section.diagram) {
          const diagram = section.diagram;
          const figure = page.locator("figure").filter({ has: page.getByRole("img", { name: diagram.alt, exact: true }) });
          await expect(figure.locator("figcaption")).toHaveText(diagram.caption);
          await expect(figure.getByTestId("diagram-text-alternative")).toContainText(plainText(diagram.alt));
          const image = figure.getByRole("img", { name: diagram.alt, exact: true });
          await expect(image).toHaveAttribute("src", `/docs-assets/${version}/${diagram.id}.svg`);
          await image.scrollIntoViewIfNeeded();
          await expect.poll(() => image.evaluate((node) => (node as HTMLImageElement).complete && (node as HTMLImageElement).naturalWidth > 0)).toBe(true);
        }
      }
      const sources = page.getByRole("navigation", { name: "Page sources", exact: true });
      expect(entry.sourceLinks.length).toBeGreaterThan(0);
      for (const source of entry.sourceLinks) {
        expect(new URL(source.href).protocol).toBe("https:");
        await expect(sources.getByRole("link", { name: source.label, exact: true })).toHaveAttribute("href", source.href);
      }
      const nextSteps = page.getByRole("navigation", { name: "Next steps", exact: true });
      expect(await nextSteps.getByRole("link").count()).toBeGreaterThan(0);
      for (const href of await nextSteps.locator("a").evaluateAll((links) => links.map((link) => link.getAttribute("href")))) {
        expect(href).toMatch(new RegExp(`^/docs/${version}/`));
      }
      await expect(page.locator('link[rel="canonical"]')).toHaveAttribute("href", `https://paykit.to${route}`);
      await expect(page.locator('meta[property="og:url"]')).toHaveAttribute("content", `https://paykit.to${route}`);
      await expect(page.locator('meta[name="robots"]')).toHaveAttribute("content", /noindex/);
      await expect(page).toHaveTitle(new RegExp(entry.title.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")));
      for (const width of [1440, 375]) {
        await page.setViewportSize({ width, height: 1000 });
        await expectNoOverflow(page);
        if (width === 375) await page.getByRole("button", { name: "Open Sidebar" }).click();
        await expect(navigation).toBeVisible();
        for (const item of documentation.pages) {
          await expect(navigation.getByRole("link", { name: item.title, exact: true })).toBeVisible();
        }
        await expect(page.getByRole("navigation", { name: "Documentation version", exact: true })).toHaveCount(0);
        if (width === 375) {
          await page.keyboard.press("Escape");
          await expect(navigation).toBeHidden();
        }
        const accessibility = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
        expect(accessibility.violations, `${route} at ${width}px: ${JSON.stringify(accessibility.violations)}`).toEqual([]);
      }
      expect(errors).toEqual([]);
    });
  }
}

for (const slug of slugs) {
  test(`direct URLs preserve ${slug} in both retained versions without a switcher`, async ({ page }) => {
    for (const version of ["coming-soon", "released"] as const) {
      const documentation = await readDocumentation(version);
      const entry = documentation.pages.find((item) => item.slug === slug)!;
      expect((await page.goto(documentPath(version, slug)))?.status()).toBe(200);
      await expect(page).toHaveURL(new RegExp(`${documentPath(version, slug)}$`));
      await expect(page.getByRole("article")).toHaveAttribute("data-doc-version", version);
      await expect(page.getByRole("heading", { level: 1 })).toHaveText(entry.title);
      await expect(page.getByTestId("docs-version-marker")).toHaveCount(0);
      await expect(page.locator('aside[aria-label="Documentation source"]')).toHaveCount(0);
      await expect(page.getByRole("link", { name: "View exact source", exact: true })).toHaveCount(0);
      await expect(page.locator(`a[href="${documentation.version.sourceUrl}"]`)).toHaveCount(0);
      const covered = documentation.version.tag ?? documentation.version.ref ?? documentation.version.label;
      const date = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" })
        .format(new Date(`${documentation.lastUpdated}T00:00:00Z`));
      const footer = sidebar(page).getByTestId("docs-footer-metadata");
      await expect(footer).toHaveText(`Covers Paykit ${covered} Last updated: ${date}`, { useInnerText: true });
      await expect(footer.locator("time")).toHaveAttribute("datetime", documentation.lastUpdated);
      const sources = page.getByRole("navigation", { name: "Page sources", exact: true });
      expect(entry.sourceLinks.length).toBeGreaterThan(0);
      for (const source of entry.sourceLinks) {
        await expect(sources.getByRole("link", { name: source.label, exact: true })).toHaveAttribute("href", source.href);
      }
      const active = sidebar(page).getByRole("link", { name: entry.title, exact: true });
      await expect(active).toHaveAttribute("href", documentPath(version, slug));
      await expect(active).toHaveAttribute("aria-current", "page");
      await expect(page.getByRole("navigation", { name: "Documentation version", exact: true })).toHaveCount(0);
    }
  });
}

test("all rendered docs links and anchors resolve; unknown routes are genuine 404s", async ({ page, request }) => {
  // This inventory traverses both snapshots and opens linked fragment pages.
  test.setTimeout(90_000);
  const internalTargets = new Set<string>();
  for (const version of versions) {
    for (const slug of slugs) {
      const route = documentPath(version, slug);
      await page.goto(route);
      const links = await page.locator("a[href]").evaluateAll((nodes) => nodes.map((node) => (node as HTMLAnchorElement).href));
      for (const href of links) {
        const target = new URL(href);
        if (target.origin !== new URL(page.url()).origin) continue;
        internalTargets.add(target.pathname);
        if (target.hash) {
          const document = target.pathname === route ? page : await page.context().newPage();
          if (document !== page) await document.goto(`${target.pathname}${target.search}`);
          expect(await document.locator(`[id="${decodeURIComponent(target.hash.slice(1))}"]`).count(), href).toBe(1);
          if (document !== page) await document.close();
        }
      }
    }
  }
  for (const href of internalTargets) expect((await request.get(href)).status(), href).toBe(200);
  for (const href of ["/docs/released/not-a-page", "/docs/coming-soon/not-a-page", "/docs/not-a-version/overview", "/docs/released/overview/extra"]) {
    expect((await request.get(href)).status(), href).toBe(404);
  }
});

for (const track of ["released", "coming-soon"] as const) {
  for (const [device, width] of [["desktop", 1440], ["phone", 375]] as const) {
    test(`${track} ${device} menu overview page goes to the landing page`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 });
      await page.goto(`/docs/${track}/overview`);
      if (device === "phone") await page.getByRole("button", { name: "Open Sidebar" }).click();
      const menu = page.locator("#nd-sidebar, #nd-sidebar-mobile").filter({ visible: true });
      await expect(menu).toHaveCount(1);
      const overview = menu.getByRole("link", { name: "overview page", exact: true });
      await expect(overview).toBeVisible();
      await expect(overview).toHaveAttribute("href", "/");
      expect(await overview.evaluate((link, target) => {
        const first = link.closest("#nd-sidebar, #nd-sidebar-mobile")?.querySelector(`a[href="${target}"]`);
        return !!first && !!(link.compareDocumentPosition(first) & Node.DOCUMENT_POSITION_FOLLOWING);
      }, `/docs/${track}/overview`)).toBe(true);
      await overview.focus();
      await page.keyboard.press("Enter");
      await expect(page).toHaveURL(/\/$/);
      expect(new URL(page.url()).pathname).toBe("/");
      await expect(page.locator("[data-paykit-docs]")).toHaveCount(0);
    });
  }
}

test("landing navigation exposes Docs on desktop and phone", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto("/");
  const desktop = page.getByRole("navigation", { name: "Main navigation", exact: true }).getByRole("link", { name: "Docs", exact: true });
  await expect(desktop).toBeVisible();
  await expect(desktop).toHaveAttribute("href", "/docs");
  await desktop.click();
  await expect(page).toHaveURL(/\/docs$/);
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto("/");
  const disclosure = page.locator('.mobile-menu > summary');
  await expect(disclosure).toHaveAccessibleName('Open navigation');
  await disclosure.click();
  const mobile = page.getByRole("navigation", { name: "Mobile navigation", exact: true }).getByRole("link", { name: "Docs", exact: true });
  await expect(mobile).toBeVisible();
  await expect(mobile).toHaveAttribute("href", "/docs");
  await mobile.click();
  await expect(page).toHaveURL(/\/docs$/);
});

test("docs skip link, page navigation, next steps and code scrolling work with a keyboard", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto("/docs");
  await page.keyboard.press("Tab");
  const skip = page.getByRole("link", { name: "Skip to Content", exact: true });
  await expect(skip).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("article")).toBeFocused();
  await page.getByRole("button", { name: "Open Sidebar" }).press("Enter");
  const navigation = sidebar(page);
  const wallets = navigation.locator('a[href="/docs/coming-soon/wallets"]');
  await wallets.focus();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/docs\/coming-soon\/wallets$/);
  const nextSteps = page.getByRole("navigation", { name: "Next steps", exact: true });
  await nextSteps.locator('a[href="/docs/coming-soon/point-of-sale"]').focus();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/docs\/coming-soon\/point-of-sale$/);
  const code = page.locator("pre").first();
  await expect(code).toBeVisible();
  await code.focus();
  await expect(code).toBeFocused();
  const canScroll = await code.evaluate((node) => node.scrollWidth > node.clientWidth);
  if (canScroll) {
    await page.keyboard.press("ArrowRight");
    await expect.poll(() => code.evaluate((node) => node.scrollLeft)).toBeGreaterThan(0);
  }
  const current = page.getByRole("link", { name: /^(View as )?Markdown$/ });
  await current.focus();
  expect(await current.evaluate((node) => getComputedStyle(node).outlineStyle)).not.toBe("none");
});

async function tabTo(page: Page, control: Locator) {
  await expect(control).toBeVisible();
  // Bound the search, but use only genuine sequential keyboard focus, not click/focus().
  for (let steps = 0; steps < 40; steps++) {
    if (await control.evaluate((node) => node === document.activeElement)) return;
    await page.keyboard.press("Tab");
  }
  await expect(control, "control must be reachable by sequential Tab").toBeFocused();
}

for (const version of versions) {
  test(`${version}: reach the Point of Sale example with only the keyboard at phone width`, async ({ page }) => {
    const docs = await readDocumentation(version);
    const pos = docs.pages.find((entry) => entry.slug === "point-of-sale");
    expect(pos, "the snapshot should contain a Point of Sale guide").toBeDefined();
    const route = documentPath(version, "point-of-sale");
    await page.setViewportSize({ width: 375, height: 812 });
    // The shared entry intentionally starts on Coming soon; Released has its own direct Overview.
    await page.goto(version === "released" ? documentPath(version, "overview") : "/docs");
    await expect(page.getByRole("article")).toHaveAttribute("data-doc-version", version);
    const trigger = page.getByRole("button", { name: "Open Sidebar", exact: true });
    await tabTo(page, trigger);
    await page.keyboard.press("Enter");
    const nav = sidebar(page);
    await expect(nav).toBeVisible();
    const link = nav.getByRole("link", { name: pos!.title, exact: true });
    await expect(link).toHaveAttribute("href", route);
    await tabTo(page, link);
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL((url) => url.pathname === route);
    await expect(page.getByRole("heading", { level: 1, name: pos!.title, exact: true })).toBeVisible();
    await expect(nav).toBeHidden();

    const example = page.getByRole("article").locator("pre").first();
    await expect(example).toHaveRole("region");
    await expect(example).toHaveAccessibleName(/\bcode\b/i);
    await tabTo(page, example);
    await page.keyboard.press("Tab");
    await expect(example).not.toBeFocused();
    await page.keyboard.press("Shift+Tab");
    await expect(example).toBeFocused();
    await expectNoOverflow(page);
  });
}

test("Coming soon Point of Sale puts the prerequisites link before the checklist in both formats", async ({ page, request }) => {
  const route = documentPath("coming-soon", "point-of-sale");
  const destination = documentPath("coming-soon", "boundaries");
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto(route);
  const section = page.locator("#integrate");
  const link = section.locator(`a[href="${destination}"]`);
  const firstStep = section.locator("ul:not(:has(a)) > li").first();
  await expect(link).toHaveCount(1);
  await expect(link).toBeVisible();
  await expect(firstStep).toBeVisible();
  const order = await link.evaluate((node) => {
    const steps = node.closest("section")!.querySelector("ul:not(:has(a)) > li")!;
    return !!(node.compareDocumentPosition(steps) & Node.DOCUMENT_POSITION_FOLLOWING)
      && node.getBoundingClientRect().bottom <= steps.getBoundingClientRect().top;
  });
  const response = await request.get(`${route}/index.md`);
  expect(response.ok()).toBe(true);
  expect(order, "HTML link must precede the first checklist step").toBe(true);
  const html = marked.parse(await response.text(), { async: false });
  const firstStepText = await firstStep.textContent();
  const actual = await page.evaluate(({ html, destination, firstStepText }) => {
    const doc = new DOMParser().parseFromString(html, "text/html");
    const anchor = doc.getElementById("integrate");
    const heading = (anchor?.closest("p") ?? anchor)?.nextElementSibling;
    if (!heading?.matches("h2")) return { linkCount: 0, ordered: false };
    const blocks: Element[] = [];
    for (let el = heading.nextElementSibling; el && !el.matches("h1, h2"); el = el.nextElementSibling) {
      blocks.push(el);
    }
    const normalize = (text: string | null) => text?.replace(/\s+/g, " ").trim();
    const links = blocks.flatMap((el) => Array.from(el.querySelectorAll("a"))).filter((a) => a.getAttribute("href") === destination);
    const step = blocks.flatMap((el) => Array.from(el.querySelectorAll("li"))).find((li) => normalize(li.textContent) === normalize(firstStepText));
    return { linkCount: links.length, ordered: !!step && links.length === 1 && !!(links[0].compareDocumentPosition(step) & Node.DOCUMENT_POSITION_FOLLOWING) };
  }, { html, destination, firstStepText });
  expect(actual, "rendered Markdown link must precede the first checklist step").toEqual({ linkCount: 1, ordered: true });
});

test("Coming soon Point of Sale visually indents soft wraps without touching shell command bytes", async ({ page, request }) => {
  const route = documentPath("coming-soon", "point-of-sale");
  const docs = await readDocumentation("coming-soon");
  const section = docs.pages.find((p) => p.slug === "point-of-sale")!.sections.find((s) => s.id === "run")!;
  const literal = section.code!.find((block) => block.language === "bash")!.code;
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto(route);
  const code = page.locator("#run pre code");
  await expect(code).toHaveCount(1);
  const measure = () => code.evaluate((node) => {
    const text = node.textContent!;
    const data = node.firstChild!;
    const offsets = [0, ...[...text.matchAll(/\n/g)].map((m) => m.index! + 1)];
    const starts: { sourceLine: number; left: number; top: number }[] = [];
    const range = document.createRange();
    offsets.forEach((offset, sourceLine) => {
      let previousTop: number | undefined;
      const end = offsets[sourceLine + 1] == null ? text.length : offsets[sourceLine + 1] - 1;
      for (let i = offset; i < end; i++) {
        if (text[i] === " ") continue;
        range.setStart(data, i);
        range.setEnd(data, i + 1);
        const { top, left } = range.getBoundingClientRect();
        if (previousTop !== top) starts.push({ sourceLine, top, left });
        previousTop = top;
      }
    });
    const pre = node.parentElement!;
    const style = getComputedStyle(pre);
    return { text, starts, whiteSpace: style.whiteSpace, indent: style.textIndent,
      supported: CSS.supports("text-indent", "3ch hanging each-line"), overflows: pre.scrollWidth > pre.clientWidth };
  });
  const original = await measure();
  expect(original.text).toBe(literal);
  const pre = code.locator("..");
  // If the authored command becomes shorter, exercise a real wrap/overflow in
  // the same rendered panel with test-only text, then restore and check it.
  async function withLongLine(check: () => Promise<void>) {
    await code.evaluate((node) => { node.textContent = `printf '%s\\n' '${"example ".repeat(16)}'\ncd demo`; });
    try { await check(); }
    finally { await code.evaluate((node, text) => { node.textContent = text; }, literal); }
  }
  const firstRows = (state: typeof original) => state.starts.filter((line) => line.sourceLine === 0);
  if (original.supported) {
    expect(original.whiteSpace).toBe("pre-wrap");
    expect(original.indent).toMatch(/hanging each-line/);
    expect(original.overflows, "wrapped commands should fit their panel").toBe(false);
    async function checkVisualWrap() {
      const state = await measure();
      const extract = firstRows(state);
      expect(extract.length, "observe a real wrapped command, not only its computed style").toBeGreaterThan(1);
      const nextCommand = state.starts.find((line) => line.sourceLine === 1)!;
      expect(nextCommand, "the next literal command must still have its own line").toBeDefined();
      expect(Math.abs(extract[0].left - nextCommand.left)).toBeLessThan(1);
      for (const continuation of extract.slice(1)) {
        expect(continuation.left - nextCommand.left).toBeGreaterThan(12);
        expect(continuation.top).toBeLessThan(nextCommand.top);
      }
    }
    if (firstRows(original).length > 1) await checkVisualWrap();
    else await withLongLine(checkVisualWrap);
  } else {
    expect(original.whiteSpace, "fallback must not show ambiguous wraps").toBe("pre");
    async function checkKeyboardScroll() {
      const state = await measure();
      expect(firstRows(state)).toHaveLength(1);
      expect(state.overflows, "exercise the actual scrollable fallback").toBe(true);
      await pre.focus();
      await expect(pre).toBeFocused();
      await page.keyboard.press("ArrowRight");
      await expect.poll(() => pre.evaluate((el) => el.scrollLeft)).toBeGreaterThan(0);
    }
    if (original.overflows) await checkKeyboardScroll();
    else await withLongLine(checkKeyboardScroll);
  }
  expect(await code.textContent()).toBe(literal);
  await expectNoOverflow(page);
  const response = await request.get(`${route}/index.md`);
  expect(response.ok()).toBe(true);
  const html = marked.parse(await response.text(), { async: false });
  const decoded = await page.evaluate((value) => {
    const doc = new DOMParser().parseFromString(value, "text/html");
    const anchor = doc.getElementById("run");
    const heading = (anchor?.closest("p") ?? anchor)?.nextElementSibling;
    if (!heading?.matches("h2")) return [];
    const code: (string | null)[] = [];
    for (let el = heading.nextElementSibling; el && !el.matches("h1, h2"); el = el.nextElementSibling) {
      code.push(...Array.from(el.querySelectorAll("pre > code"), (block) => block.textContent));
    }
    return code;
  }, html);
  expect(decoded).toContain(literal);
});


for (const version of versions) {
  test(`${version}: phone output wraps without changing copied or exported stdout`, async ({ page, context, request }) => {
    await context.grantPermissions(["clipboard-read", "clipboard-write"]);
    await page.setViewportSize({ width: 375, height: 812 });
    const snapshot = await readDocumentation(version);
    for (const slug of ["wallets", "point-of-sale"]) {
      const route = documentPath(version, slug);
      const text = snapshot.pages.find((entry) => entry.slug === slug)!.sections.find(({ id }) => id === "expected")!
        .code!.find((block) => block.language === "text")!.code;
      await page.goto(route);
      const pre = page.locator("#expected pre");
      const code = pre.locator("code");
      expect(await code.textContent()).toBe(text);
      expect(await pre.evaluate((node) => ({ whiteSpace: getComputedStyle(node).whiteSpace, fits: node.scrollWidth === node.clientWidth })))
        .toEqual({ whiteSpace: "pre-wrap", fits: true });
      await code.scrollIntoViewIfNeeded();
      await code.evaluate((node) => {
        const range = document.createRange();
        range.selectNodeContents(node);
        const selection = window.getSelection()!;
        selection.removeAllRanges();
        selection.addRange(range);
      });
      await page.keyboard.press("Control+c");
      await expect.poll(() => page.evaluate(() => navigator.clipboard.readText())).toBe(text);
      const markdown = await request.get(`${route}/index.md`);
      expect(markdown.ok()).toBe(true);
      const html = marked.parse(await markdown.text(), { async: false });
      expect(await page.evaluate((body) => Array.from(new DOMParser().parseFromString(body, "text/html")
        .querySelectorAll("pre code"), (el) => el.textContent), html)).toContain(text);
    }
  });
}

test("phone table of contents follows an existing section anchor", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto("/docs");
  const entry = (await readDocumentation("coming-soon")).pages[0];
  const section = entry.sections[1];
  const toggle = page.getByRole("button", { name: "On this page" });
  await expect(toggle).toBeVisible();
  await expect(page.getByRole("navigation", { name: "On this page" })).toBeHidden();
  await toggle.press("Enter");
  const link = page.locator('[data-toc-popover]').getByRole("link", { name: section.title, exact: true });
  await expect(link).toHaveAttribute("href", `#${section.id}`);
  await link.press("Enter");
  await expect(page).toHaveURL((url) => url.hash === `#${section.id}`);
  await expect(page.locator(`[id="${section.id}-title"]`)).toBeInViewport();
  await expect(link).toBeHidden();
});


test("delivered Markdown preserves the native article's headings, anchors, technical links, diagrams and exact code", async ({ page, request }) => {
  const routes = ["/docs", ...versions.flatMap((version) => slugs.map((slug) => documentPath(version, slug)))];
  for (const route of routes) {
    await page.goto(route);
    const response = await request.get(`${route}/index.md`);
    expect(response.status()).toBe(200);
    const raw = await response.text();
    expect(raw, route).toMatch(/^# .+\n\n\S/);
    expect(raw, route).not.toMatch(/Skip to documentation|Back to Paykit|View as Markdown/);
    const markdown = marked.parse(raw, { async: false });
    const { web, plain, webCoverage, exportCoverage, webAction, exportAction, outlineMatches } = await page.evaluate((body) => {
      const docs = document.querySelector("main article")!.cloneNode(true) as HTMLElement;
      docs.querySelectorAll('[aria-hidden="true"]').forEach((node) => node.remove());
      const parsed = new DOMParser().parseFromString(body, "text/html");
      const articleStart = docs.querySelector("h1")!;
      const plainStart = parsed.querySelector("h1")!;
      const inventory = (root: ParentNode, first: Element, isWeb = false) => {
        const nodes = (selector: string, boundary?: Element) => [...root.querySelectorAll(selector)].filter((node) =>
          !boundary || node === boundary || !!(boundary.compareDocumentPosition(node) & Node.DOCUMENT_POSITION_FOLLOWING));
        const text = (node: Element) => node.textContent!.replace(/\s+/g, " ").trim();
        return {
          headings: nodes("h1,h2,h3,h4,h5,h6", first).map((el) => [el.tagName, text(el)]),
          ids: nodes(isWeb ? "section[id]" : "a[id]").map((el) => el.id).sort(),
          links: nodes("a[href]", first).map((el) => [el.getAttribute("href"), text(el)]),
          code: nodes("code", first).map((el) => el.textContent),
          images: nodes("img", first).map((el) => [el.getAttribute("src"), el.getAttribute("alt")]),
        };
      };
      // The docs article has no coverage paragraph. The established Markdown
      // footer still has one; match and remove only that paragraph for parity.
      const coverage = (root: ParentNode) => [...root.querySelectorAll("p")].filter((p) =>
        p.textContent?.startsWith("Covers Paykit ") && p.querySelector('a[href="https://github.com/pubky/paykit-rs/releases"]'));
      const webCoverage = coverage(docs).length;
      const exportCoverage = coverage(parsed);
      const legacyCount = exportCoverage.length;
      exportCoverage.forEach((p) => p.remove());
      // Check the export outline against real section IDs, then compare the
      // article links separately from these Markdown-only outline links.
      const firstSection = parsed.getElementById(docs.querySelector("section")!.id)!;
      const sections = [...docs.querySelectorAll("section[id]")].map((section) => `#${section.id}`);
      const outline = [...parsed.querySelectorAll("a[href^='#']")].filter((link) =>
        !!(link.compareDocumentPosition(firstSection) & Node.DOCUMENT_POSITION_FOLLOWING));
      const anchors = outline.map((link) => link.getAttribute("href"));
      outline.forEach((link) => link.remove());
      const webAction = [...docs.querySelectorAll("a")].filter((link) =>
        /^(View as )?Markdown$/.test(link.textContent!)).map((link) => link.getAttribute("href"));
      docs.querySelector('a[href="#docs-content"]')?.remove();
      docs.querySelectorAll('nav[aria-label="Next steps"] a span').forEach((label) => label.append(": "));
      const exportAction = [...parsed.querySelectorAll("a[href]")].filter((link) => webAction.includes(link.getAttribute("href"))).length;
      return { web: inventory(docs, articleStart, true), plain: inventory(parsed, plainStart), webCoverage, exportCoverage: legacyCount, webAction, exportAction,
        outlineMatches: JSON.stringify(anchors) === JSON.stringify(sections.length > 1 ? sections : []) };
    }, markdown);
    expect(webCoverage, route).toBe(0);
    expect(exportCoverage, route).toBe(1);
    expect(webAction, route).toEqual([`${route}/markdown`]);
    expect(exportAction, route).toBe(0);
    expect(outlineMatches, route).toBe(true);
    expect(web, route).toEqual(plain);
  }
});
