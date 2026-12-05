import type { AssetNode } from './api'

export function pruneDeletedAsset(nodes: AssetNode[], id: string): AssetNode[] {
  return nodes.flatMap((node) => {
    if (node.id === id) {
      return node.kind === 'video'
        ? node.children.map((child) => ({ ...child, source_asset_id: node.source_asset_id }))
        : []
    }
    return [{ ...node, children: pruneDeletedAsset(node.children, id) }]
  })
}

export function setCachedRating(nodes: AssetNode[], id: string, rating: -1 | 0 | 1): AssetNode[] {
  return nodes.map((node) => node.id === id
    ? { ...node, rating }
    : { ...node, children: setCachedRating(node.children, id, rating) })
}
