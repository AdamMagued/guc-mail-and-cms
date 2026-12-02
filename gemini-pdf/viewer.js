import { getDocument, PDFWorker } from "pdfjs-dist/build/pdf.mjs";
import { WorkerMessageHandler } from "pdfjs-dist/build/pdf.worker.mjs";

globalThis.pdfjsWorker = { WorkerMessageHandler };

const canvas = document.querySelector("canvas");
const status = document.querySelector("[role=status]");
const previous = document.querySelector("#previous");
const next = document.querySelector("#next");
const download = document.querySelector("#download");
const embedded = document.getElementById("original-pdf");
let pdf;
let pageNumber = 1;
let busy = false;
let hostOrigin = "*";

function send(message) {
    if (embedded) return;
    parent.postMessage({ jsonrpc: "2.0", ...message }, hostOrigin);
}

async function showPage(number) {
    if (busy || !pdf || number < 1 || number > pdf.numPages) return;
    busy = true;
    previous.disabled = next.disabled = true;
    try {
        const page = await pdf.getPage(number);
        const original = page.getViewport({ scale: 1 });
        const available = canvas.parentElement.clientWidth;
        const ratio = Math.min(window.devicePixelRatio || 1, 2);
        const viewport = page.getViewport({ scale: Math.min(available / original.width, 1.5) * ratio });
        canvas.width = Math.ceil(viewport.width);
        canvas.height = Math.ceil(viewport.height);
        await page.render({ canvas, viewport }).promise;
        pageNumber = number;
        status.textContent = `Page ${pageNumber} of ${pdf.numPages}`;
    } catch {
        status.textContent = "This page could not be displayed. Download the original PDF to read it.";
    } finally {
        busy = false;
        previous.disabled = pageNumber <= 1;
        next.disabled = pageNumber >= pdf.numPages;
        send({ method: "ui/notifications/size-changed", params: { height: document.body.offsetHeight } });
    }
}

previous.onclick = () => showPage(pageNumber - 1);
next.onclick = () => showPage(pageNumber + 1);
download.onclick = () => {
    const url = download.dataset.url;
    if (embedded) {
        const original = new URL(location.href);
        original.searchParams.delete("view");
        location.assign(original.href);
        return;
    }
    if (url) send({ id: 2, method: "ui/open-link", params: { url } });
};

window.addEventListener("message", async (event) => {
    if (embedded || event.source !== parent || (hostOrigin !== "*" && event.origin !== hostOrigin)) return;
    const message = event.data;
    if (message?.jsonrpc !== "2.0") return;
    if (message.id === 1 && message.result) {
        if (event.origin !== "null") hostOrigin = event.origin;
        send({ method: "ui/notifications/initialized", params: {} });
        return;
    }
    if (message.method === "ping") {
        send({ id: message.id, result: {} });
        return;
    }
    if (message.method !== "ui/notifications/tool-result") return;
    const result = message.params;
    const text = result.content?.find((block) => block.type === "text")?.text || "";
    const link = result._meta?.["guc/downloadUrl"] || result.structuredContent?.download_url
        || text.match(/\[Open the original PDF\]\((https:\/\/[^\s)]+)\)/)?.[1];
    if (link) {
        try {
            const url = new URL(link);
            const downloadPaths = new Map([
                ["https://adammagued.com", "/guc/download"],
                ["https://guc-student-connector.vercel.app", "/download"],
            ]);
            if (downloadPaths.get(url.origin) === url.pathname && url.searchParams.has("token")) {
                download.dataset.url = url.href;
                download.disabled = false;
            }
        } catch {
            // The original attachment can still be displayed.
        }
    }
    const resource = result._meta?.["guc/pdf"] || result.content?.find((block) =>
        block.type === "resource" && block.resource?.mimeType === "application/pdf")?.resource;
    if (resource?.mimeType !== "application/pdf" || !resource.blob) {
        status.textContent = "PDF preview unavailable. Open the original download link.";
        return;
    }
    await openPdf(resource.blob);
});

async function openPdf(blob) {
    status.textContent = "Opening PDF…";
    try {
        const bytes = Uint8Array.from(atob(blob), (character) => character.charCodeAt(0));
        pdf = await getDocument({ data: bytes, worker: new PDFWorker(), isEvalSupported: false, useWasm: false }).promise;
        await showPage(1);
    } catch {
        status.textContent = "PDF preview unavailable. Download the original PDF to read it.";
    }
}

if (embedded) {
    download.disabled = false;
    openPdf(embedded.content.textContent);
} else send({ id: 1, method: "ui/initialize", params: {
    protocolVersion: "2026-01-26",
    appInfo: { name: "GUC PDF viewer", version: "1.0.0" },
    appCapabilities: {},
} });
