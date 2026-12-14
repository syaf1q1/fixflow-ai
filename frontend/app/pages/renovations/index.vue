<script setup lang="ts">
// Renovation applications from /renovate (FR-26, FR-27). Design: docs/WORKFLOWS.md, section 4.2.
// TODO (Day 4):
//   - GET /renovations?status= -> unit, work, contractor company, dates, workers, code_problems, AI summary
//   - Approve (creates permit number) or Reject with a reason -> POST /renovations/:id/decision
//   - Search by permit number (guardhouse check); mark deposit paid / refunded
// Show resident text with {{ }} only. Never use v-html with resident text.
definePageMeta({ roles: ['staff', 'admin'] })
</script>

<template>
  <section>
    <h1>Renovations</h1>
    <p>TODO: applications waiting for approval, approved permits, permit search.</p>
  </section>
</template>
