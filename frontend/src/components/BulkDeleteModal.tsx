import { useState } from 'react'
import type { DeleteResult } from '../lib/api'
import { ConfirmModal } from './ConfirmModal'

export function BulkDeleteModal({ ids, plan, onConfirm, onCancel }: {
  ids: string[]
  plan: DeleteResult
  onConfirm: () => void
  onCancel: () => void
}) {
  const [confirmLiked, setConfirmLiked] = useState(false)
  const liked = plan.liked_ids.length
  if (confirmLiked) {
    return (
      <ConfirmModal key="liked" title="Delete liked items too?" confirmLabel="Delete liked items" danger
        onConfirm={onConfirm} onCancel={onCancel}>
        {liked} liked item{liked === 1 ? '' : 's'} will be permanently deleted. Are you sure?
      </ConfirmModal>
    )
  }
  return (
    <ConfirmModal key="review" title={`Delete ${ids.length} selected item${ids.length === 1 ? '' : 's'}?`}
      confirmLabel={liked ? 'Continue' : 'Delete'} danger
      onConfirm={liked ? () => setConfirmLiked(true) : onConfirm} onCancel={onCancel}>
      {plan.count} item{plan.count === 1 ? '' : 's'} will be deleted. Deleting an image also deletes its derived items;
      deleting only a video keeps its descendants. This can't be undone.
      {liked > 0 && ` This includes ${liked} liked item${liked === 1 ? '' : 's'}.`}
    </ConfirmModal>
  )
}
