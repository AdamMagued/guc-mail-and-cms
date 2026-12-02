import { readFile, writeFile } from "node:fs/promises";
import { gzipSync } from "node:zlib";
import { build } from "esbuild";

const { outputFiles } = await build({
    entryPoints: ["viewer.js"],
    bundle: true,
    minify: true,
    format: "esm",
    legalComments: "inline",
    write: false,
});
const html = await readFile("viewer.html", "utf8");
const script = outputFiles[0].text.replace(/<\/script/gi, "<\\/script");
await writeFile("../gemini-pdf.html.gz", gzipSync(`${html}<script type="module">${script}</script>`));
