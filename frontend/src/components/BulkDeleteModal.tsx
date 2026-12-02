import { useState } from 'react'
import type { DeleteResult } from '../lib/api'
import { ConfirmModal } from './ConfirmModal'
import { useI18n } from '../i18n/I18nProvider'

export function BulkDeleteModal({ ids, plan, onConfirm, onCancel }: {
  ids: string[]
  plan: DeleteResult
  onConfirm: () => void
  onCancel: () => void
}) {
  const { t } = useI18n()
  const [confirmLiked, setConfirmLiked] = useState(false)
  const liked = plan.liked_ids.length
  if (confirmLiked) {
    return (
      <ConfirmModal key="liked" title={t('deleteLikedTitle')} confirmLabel={t('deleteLiked')} danger
        onConfirm={onConfirm} onCancel={onCancel}>
        {t('deleteLikedDescription', { count: liked })}
      </ConfirmModal>
    )
  }
  return (
    <ConfirmModal key="review" title={t('deleteSelectedTitle', { count: ids.length })}
      confirmLabel={t(liked ? 'continue' : 'delete')} danger
      onConfirm={liked ? () => setConfirmLiked(true) : onConfirm} onCancel={onCancel}>
      {t('deleteItemsDescription', { count: plan.count })}
      {liked > 0 && ` ${t('includesLiked', { count: liked })}`}
    </ConfirmModal>
  )
}
