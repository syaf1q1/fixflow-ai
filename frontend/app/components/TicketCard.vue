<script setup lang="ts">
const props = defineProps<{ row: TicketRow, now: number, showPhotos: boolean }>()
const photoFailed = ref(false)
const apiBase = String(useRuntimeConfig().public.apiBase).replace(/\/$/, '')

const { areaLabel } = usePropertyAreas()
const location = computed(() => {
  const { unit, block, location } = props.row
  const area = location ? LOCATION_LABELS[location] ?? location : ''
  return [block ? areaLabel.value + ' ' + block : '', unit, area].filter(Boolean).join(' · ') || 'Location not given'
})
const status = computed(() => STATUS_LABELS[props.row.status] ?? props.row.status)
</script>

<template>
  <NuxtLink class="issue" :to="'/complaints/' + row.id">
    <div class="reference">
      <strong>{{ row.ticket }}</strong>
      <UrgencyBadge :level="row.urgency" />
      <small :title="malaysiaTime(row.created_at)">{{ ageText(row.created_at, now) }} ago</small>
    </div>
    <h3>{{ row.preview || row.ticket }}</h3>
    <div class="where">
      <span><FlowIcon name="pin" />{{ location }}</span>
      <span v-if="row.closed_at && ['closed', 'rejected'].includes(row.status)" class="deadline finished"
            :title="malaysiaTime(row.closed_at)">
        <FlowIcon name="check" />{{ row.status === 'rejected' ? 'Rejected' : 'Closed' }} {{ ageText(row.closed_at, now) }} ago
      </span>
      <span v-else-if="row.due_at || row.overdue" class="deadline" :class="{ overdue: row.overdue }"
            :title="malaysiaTime(row.due_at)">
        <FlowIcon name="clock" />{{ row.overdue ? 'Overdue' : dueText(row.due_at, false, now) }}
      </span>
    </div>
    <div class="context">
      <span class="capitalize">{{ row.type || 'Not sorted' }}</span>
      <span v-if="row.route">{{ ROUTE_LABELS[row.route] ?? row.route }}</span>
      <span>{{ status }}</span>
      <span v-if="row.company">{{ row.company }}</span>
      <span v-if="row.source !== 'telegram'">{{ SOURCE_LABELS[row.source] ?? row.source }}</span>
      <span v-if="row.language" class="lang" title="Shown in English for staff">{{ LANGUAGE_LABELS[row.language] }}</span>
      <span v-if="row.input_kind && row.input_kind !== 'text'">{{ INPUT_LABELS[row.input_kind] }}</span>
      <span v-if="row.reports > 1" class="reports"><FlowIcon name="users" /> {{ row.reports }} reports</span>
      <span v-if="row.reopened && !['closed', 'rejected'].includes(row.status)" class="reopened">
        <FlowIcon name="history" /> Reopened{{ row.reopened > 1 ? ` ×${row.reopened}` : '' }}
      </span>
      <span v-if="row.escalated" class="reopened"><FlowIcon name="siren" /> Escalated</span>
      <span v-if="row.owner" class="owner" :title="`Responsible: ${row.owner}`"><FlowIcon name="account" /> {{ row.owner.split('@')[0].split('+').pop() }}</span>
      <span v-if="row.feedback && row.status === 'closed'" :class="'fb-' + row.feedback">{{ FEEDBACK_LABELS[row.feedback] }}</span>
      <span v-if="row.has_photo && (!showPhotos || photoFailed)"><FlowIcon name="photo" /> {{ photoFailed ? 'Photo unavailable' : 'Photo' }}</span>
    </div>
    <!-- The original staff-only endpoint checks the session cookie for each photo. -->
    <img v-if="row.has_photo && showPhotos && !photoFailed" loading="lazy" decoding="async"
         crossorigin="use-credentials" :src="apiBase + '/complaints/' + row.id + '/photo'"
         :alt="'Report photo for ' + row.ticket" @error="photoFailed = true">
  </NuxtLink>
</template>

<style scoped>
.issue {
  background: var(--panel);
  display: flex;
  flex-direction: column;
  gap: 9px;
  padding: clamp(12px, 1vw, 16px);
  color: var(--ink);
  border-radius: 11px;
  border: 1px solid var(--line);
  box-shadow: 0 2px 5px #1e2e3e09;
  font-weight: 450;
  overflow-wrap: anywhere;
  min-width: 0;
  transition: border-color .16s, box-shadow .16s;
}
.issue:hover { text-decoration: none; border-color: var(--gold-line); box-shadow: 0 4px 15px #3e321b16; }
.reference, .where, .where span, .context { display: flex; align-items: center; }
.reference { gap: 6px; flex-wrap: wrap; font-size: 14px; }
.reference strong { line-height: 1.2; color: var(--accent); font-weight: 500; }
.reference small { font-size: 13.5px; color: var(--muted); margin-left: auto; }
.reference .urgency { font-size: 13.5px; padding: 3px 6px; }
h3 { font-size: clamp(16px, 1.15vw, 19px); line-height: 1.26; letter-spacing: -.026em; font-weight: 500; }
.where { justify-content: space-between; gap: 6px 14px; flex-wrap: wrap; font-size: 14px; color: #474f58; }
.where span { gap: 6px; }
.deadline { white-space: nowrap; }
.deadline.finished { color: #15803d; }
.context { flex-wrap: wrap; gap: 3px 14px; overflow: hidden; color: var(--muted); font-size: 14px; }
.context span { position: relative; }
.context .icon { width: 14px; height: 14px; }
.context span + span::before { content: '·'; position: absolute; left: -9px; }
.context .reports { color: var(--violet); font-weight: 500; }
.context .reopened { color: var(--red); font-weight: 500; }
.context .owner { color: var(--accent); font-weight: 500; }
.context .lang { color: var(--violet); font-weight: 500; }
img { width: 100%; aspect-ratio: 2.65; border-radius: 10px; object-fit: cover; margin-top: 2px; background: var(--soft); }
.where .icon, .reference :deep(.icon) { width: 14px; height: 14px; }
.context { border-top: 1px solid var(--line); padding-top: 8px; font-size: 13.5px; }
</style>
