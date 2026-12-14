<script setup lang="ts">
// Staff ticket monitoring screen (FR-21, FR-21a). Design: docs/WORKFLOWS.md, section 3.
// TODO (Day 4):
//   - GET /complaints?route=&status=&urgency=&type=&block=&contractor=&q=   (filters checked on the server)
//   - GET /complaints/summary -> counts: open, emergency, waiting_approval, overdue, auto_replied_today
//   - Tabs: All | Needs approval | Staff tickets | Auto-replied | Renovations (link to /renovations)
//   - Table: ticket no, age, due (red OVERDUE), urgency, type, where, route, status, assigned company
//   - Order comes from the server (backend/app/sla.py queue_sort_key): emergency, overdue, due time
//   - Refresh every 30 seconds with setInterval; clear it in onBeforeUnmount
// Show resident text with {{ }} only (it escapes HTML). Never use v-html with resident text.
definePageMeta({ roles: ['staff', 'admin'] })
</script>

<template>
  <section>
    <h1>Tickets</h1>
    <p>TODO: count tiles, route tabs, filters and the ticket table.</p>
  </section>
</template>
