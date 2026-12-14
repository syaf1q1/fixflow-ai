<script setup lang="ts">
// Ticket page (FR-21b, FR-22, FR-23). Design: docs/WORKFLOWS.md, section 3.
// TODO (Day 4):
//   - GET /complaints/:id -> text, photo, unit/area, AI result, final route + route_reasons, draft, timeline
//   - Routes auto_reply / approval: edit draft, Approve or Reject -> POST /complaints/:id/decision
//   - Route staff, common area: assign a JMB panel company (filtered by trade) -> POST /complaints/:id/assign
//   - Close after the contractor marks done -> POST /complaints/:id/close (bot tells the resident)
//   - Timeline from complaint_events
// Show resident text with {{ }} only. Never use v-html with resident text.
const route = useRoute()
definePageMeta({ roles: ['staff', 'admin'] })
</script>

<template>
  <section>
    <h1>Ticket FF-{{ String(route.params.id).padStart(6, '0') }}</h1>
    <p>TODO: AI result, route reasons, draft editor, approve/reject, assign contractor, timeline.</p>
  </section>
</template>
