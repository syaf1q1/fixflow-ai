<script setup lang="ts">
defineProps<{ level: Urgency | null }>()
</script>

<template>
  <span class="chip urgency" :class="level && 'u-' + level">
    <FlowIcon v-if="level" :name="level === 'low' ? 'down' : level === 'emergency' ? 'siren' : level" />
    {{ level ?? 'Not sorted' }}
  </span>
</template>
