<script setup lang="ts">
import { Card, CardHeader, CardContent } from '@/components/ui/card'
defineProps<{ heading?: string }>()
</script>

<template>
  <Card class="section-panel">
    <CardHeader v-if="$slots.header || heading">
      <slot name="header">
        <h2>{{ heading }}</h2>
      </slot>
    </CardHeader>
    <CardContent><slot /></CardContent>
  </Card>
</template>
