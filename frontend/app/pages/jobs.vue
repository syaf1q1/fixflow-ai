<script setup lang="ts">
// JMB contractor job list (FR-24). Only for logins with role "contractor".
// Owner-appointed contractors have no login (docs/WORKFLOWS.md, section 4).
// TODO (Day 4): GET /jobs (only this contractor's company, checked on the server).
//   Buttons: Accept -> In progress -> Done (note + photo) -> POST /jobs/:id/status
//   (Should have) enter a quote; above the limit it waits for JMB approval before work starts.
//   Show unit/area and job note only: no resident names or phone numbers.
definePageMeta({ roles: ['contractor'] })
</script>

<template>
  <section>
    <h1>My jobs</h1>
    <p>TODO: list of assigned jobs with status buttons.</p>
  </section>
</template>
