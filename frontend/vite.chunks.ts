/**
 * Splits the vendor code of both builds (console and job page) into stable
 * chunks, so no single chunk grows past Vite's size warning. Monaco is left
 * alone: the console lazy-loads it into a chunk of its own.
 */
export function vendorChunks(id: string): string | undefined {
  if (!id.includes('node_modules')) return
  if (id.includes('monaco-editor')) return
  if (id.includes('primereact')) return 'primereact'
  if (/[\/](react|react-dom|react-router|react-router-dom|scheduler)[\/]/.test(id)) return 'react'
  if (/[\/](react-markdown|remark-|micromark|mdast-|unified|hast-)/.test(id)) return 'markdown'
}
