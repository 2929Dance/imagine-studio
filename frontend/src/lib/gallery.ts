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
