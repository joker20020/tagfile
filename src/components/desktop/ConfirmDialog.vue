<script setup lang="ts">
import { Dialog, DialogContent, DialogTitle, DialogDescription, DialogFooter } from '@/components/ui/dialog'
import { Button } from '@/components/ui/button'
import { prompt } from '@/services/notify'
</script>

<template>
  <Dialog v-if="prompt" open @update:open="!$event && prompt?.finish(false)">
    <DialogContent class="confirmation" :show-close-button="false">
      <DialogTitle>{{ prompt.title }}</DialogTitle>
      <DialogDescription class="break-all">{{ prompt.message }}</DialogDescription>
      <DialogFooter>
        <Button variant="outline" @click="prompt.finish(false)">{{ prompt.cancel }}</Button>
        <Button data-confirm @click="prompt.finish(true)">{{ prompt.confirm }}</Button>
      </DialogFooter>
    </DialogContent>
  </Dialog>
</template>
