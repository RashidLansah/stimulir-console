declare module 'html-docx-js-typescript' {
  export function asBlob(sourceHtml: string): Blob;
}

declare module 'html2pdf.js' {
  export interface Html2PdfWorker {
    set(options: Record<string, unknown>): Html2PdfWorker;
    from(source: HTMLElement | string, sourceType?: 'element' | 'string' | 'canvas' | 'img'): Html2PdfWorker;
    toPdf(): Html2PdfWorker;
    outputPdf(type?: string, options?: unknown): Promise<Blob | string | ArrayBuffer>;
  }

  export interface Html2PdfFactory {
    (): Html2PdfWorker;
  }

  const html2pdf: Html2PdfFactory;
  export default html2pdf;
}
