import { readFile } from "node:fs/promises";

const readme = await readFile(new URL("../README.md", import.meta.url), "utf8");
const readmeLines = readme.split(/\r?\n/);
const sectionStart = readmeLines.indexOf("## 제품 링크");

if (sectionStart === -1) {
  throw new Error("README.md에 '제품 링크' 섹션이 없습니다.");
}

const nextSection = readmeLines.findIndex(
  (line, index) => index > sectionStart && line.startsWith("## "),
);
const sectionLines = readmeLines.slice(
  sectionStart + 1,
  nextSection === -1 ? undefined : nextSection,
);

const expectedProducts = ["Stream Recorder", "DinoForge Cookie Bridge"];
const expectedLabels = ["설치", "지원", "개인정보처리방침"];
const rows = sectionLines
  .map((line) => line.trim())
  .filter((line) => line.startsWith("- "));

if (rows.length !== expectedProducts.length) {
  throw new Error(
    `제품 링크 행이 ${expectedProducts.length}개여야 하지만 ${rows.length}개입니다.`,
  );
}

const links = [];

for (const [index, row] of rows.entries()) {
  const product = expectedProducts[index];
  if (!row.startsWith(`- **${product}**`)) {
    throw new Error(`제품 링크 ${index + 1}행은 '${product}'이어야 합니다.`);
  }

  const rowLinks = [...row.matchAll(/\[([^\]]+)\]\((https:\/\/[^\s)]+)\)/g)].map(
    ([, label, href]) => ({ label, href }),
  );

  if (
    rowLinks.length !== expectedLabels.length ||
    rowLinks.some(({ label }, linkIndex) => label !== expectedLabels[linkIndex])
  ) {
    throw new Error(
      `${product} 행은 설치·지원·개인정보처리방침 링크를 순서대로 하나씩 포함해야 합니다.`,
    );
  }

  links.push(...rowLinks.map((link) => ({ ...link, product })));
}

const timeoutMs = 15_000;
const results = await Promise.allSettled(
  links.map(async ({ href, label, product }) => {
    // Send a plain request with no cookies, credentials, or authorization token.
    const response = await fetch(href, {
      method: "GET",
      redirect: "follow",
      signal: AbortSignal.timeout(timeoutMs),
      headers: {
        accept: "text/html,application/xhtml+xml",
        "user-agent": "DinoForge-public-link-check/1.0",
      },
    });
    await response.body?.cancel();

    const finalUrl = new URL(response.url);
    if (!/^https:$/.test(finalUrl.protocol)) {
      throw new Error(`HTTPS가 아닌 주소로 이동했습니다: ${response.url}`);
    }
    if (/(?:^|\/)(?:login|signin|sign-in)(?:\/|$)/i.test(finalUrl.pathname)) {
      throw new Error(`로그인 페이지로 이동했습니다: ${response.url}`);
    }
    if (response.status < 200 || response.status >= 300) {
      throw new Error(`HTTP ${response.status}: ${response.url}`);
    }

    return { product, label, href, status: response.status, finalUrl: response.url };
  }),
);

const failures = [];
for (const [index, result] of results.entries()) {
  if (result.status === "fulfilled") {
    const { product, label, status, finalUrl } = result.value;
    console.log(`OK ${product} / ${label}: HTTP ${status} ${finalUrl}`);
  } else {
    const { product, label, href } = links[index];
    failures.push(`${product} / ${label}: ${href} — ${String(result.reason)}`);
  }
}

if (failures.length > 0) {
  console.error(`\n비로그인 링크 검사 실패 ${failures.length}건:`);
  for (const failure of failures) console.error(`- ${failure}`);
  process.exitCode = 1;
} else {
  console.log(`\n비로그인 공개 링크 ${links.length}개 확인을 통과했습니다.`);
}
