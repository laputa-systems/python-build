#include <expat.h>
#include <Python.h>

#include <stdint.h>
#include <stddef.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define MAX_ALLOCATIONS 8192

typedef struct {
  void *pointer;
  size_t size;
} allocation;

static allocation allocations[MAX_ALLOCATIONS];
static size_t allocation_count;
static int bad_free;
static int fail_realloc;
static void *fail_realloc_pointer;
static int fail_allocation;
static PyMemAllocatorEx pymem;
static size_t find_allocation(void *pointer);

static void *tracked_pymem_malloc(void *context, size_t size) {
  (void)context;
  if (fail_allocation) {
    return NULL;
  }
  void *pointer = pymem.malloc(pymem.ctx, size);
  if (pointer == NULL || allocation_count == MAX_ALLOCATIONS) {
    pymem.free(pymem.ctx, pointer);
    return NULL;
  }
  allocations[allocation_count++] = (allocation){pointer, size ? size : 1};
  return pointer;
}

static void *tracked_pymem_calloc(void *context, size_t count, size_t size) {
  (void)context;
  if (size != 0 && count > SIZE_MAX / size) {
    return NULL;
  }
  void *pointer = pymem.calloc(pymem.ctx, count, size);
  if (pointer == NULL || allocation_count == MAX_ALLOCATIONS) {
    pymem.free(pymem.ctx, pointer);
    return NULL;
  }
  size_t total = count * size;
  allocations[allocation_count++] = (allocation){pointer, total ? total : 1};
  return pointer;
}

static void *tracked_pymem_realloc(void *context, void *pointer, size_t size) {
  (void)context;
  if (fail_allocation) {
    return NULL;
  }
  if (fail_realloc && pointer == fail_realloc_pointer) {
    return NULL;
  }
  if (pointer == NULL) {
    return tracked_pymem_malloc(NULL, size);
  }
  size_t index = find_allocation(pointer);
  if (index == allocation_count) {
    bad_free = 1;
    return NULL;
  }
  void *replacement = pymem.realloc(pymem.ctx, pointer, size);
  if (replacement != NULL) {
    allocations[index] = (allocation){replacement, size ? size : 1};
  }
  return replacement;
}

static void tracked_pymem_free(void *context, void *pointer) {
  (void)context;
  if (pointer == NULL) {
    return;
  }
  size_t index = find_allocation(pointer);
  if (index == allocation_count) {
    bad_free = 1;
    return;
  }
  pymem.free(pymem.ctx, pointer);
  allocations[index] = allocations[--allocation_count];
}

static size_t find_allocation(void *pointer) {
  for (size_t i = 0; i < allocation_count; ++i) {
    if (allocations[i].pointer == pointer) {
      return i;
    }
  }
  return allocation_count;
}

static int is_pymem_allocation(const void *pointer, size_t size) {
  uintptr_t address = (uintptr_t)pointer;
  for (size_t i = 0; i < allocation_count; ++i) {
    uintptr_t start = (uintptr_t)allocations[i].pointer;
    if (address >= start && address - start <= allocations[i].size &&
        size <= allocations[i].size - (address - start)) {
      return 1;
    }
  }
  return 0;
}

static int range_check_accepts_aligned_interior(void) {
  _Alignas(max_align_t) unsigned char block[64];
  size_t offset = sizeof(max_align_t);
  allocations[0] = (allocation){block, sizeof(block)};
  allocation_count = 1;
  int accepted = is_pymem_allocation(block + offset, sizeof(block) - offset);
  allocation_count = 0;
  return accepted;
}

int main(void) {
  if (!range_check_accepts_aligned_interior()) {
    fputs("allocator range check rejected aligned interior storage\n", stderr);
    return 14;
  }
  Py_Initialize();
  PyMem_GetAllocator(PYMEM_DOMAIN_MEM, &pymem);
  PyMemAllocatorEx tracked = {
      .ctx = NULL,
      .malloc = tracked_pymem_malloc,
      .calloc = tracked_pymem_calloc,
      .realloc = tracked_pymem_realloc,
      .free = tracked_pymem_free,
  };
  PyMem_SetAllocator(PYMEM_DOMAIN_MEM, &tracked);
  size_t baseline_allocations = allocation_count;
  XML_Memory_Handling_Suite memory = {
      PyMem_Malloc, PyMem_Realloc, PyMem_Free};
  XML_Parser parser = XML_ParserCreate_MM(NULL, &memory, NULL);
  if (parser == NULL) {
    fputs("XML_ParserCreate_MM failed\n", stderr);
    PyMem_SetAllocator(PYMEM_DOMAIN_MEM, &pymem);
    Py_Finalize();
    return 10;
  }

  XML_Parser child = XML_ExternalEntityParserCreate(parser, NULL, NULL);
  if (child == NULL) {
    fputs("XML_ExternalEntityParserCreate failed\n", stderr);
    XML_ParserFree(parser);
    PyMem_SetAllocator(PYMEM_DOMAIN_MEM, &pymem);
    Py_Finalize();
    return 26;
  }
  void *child_buffer = XML_GetBuffer(child, 8);
  if (child_buffer == NULL || !is_pymem_allocation(child_buffer, 8)) {
    fputs("external parser input buffer escaped the supplied allocator\n",
          stderr);
    XML_ParserFree(child);
    XML_ParserFree(parser);
    PyMem_SetAllocator(PYMEM_DOMAIN_MEM, &pymem);
    Py_Finalize();
    return 27;
  }
  XML_ParserFree(child);

  fail_allocation = 1;
  if (XML_GetBuffer(parser, INT_MAX) != NULL ||
      XML_GetErrorCode(parser) != XML_ERROR_NO_MEMORY) {
    fputs("maximum XML_GetBuffer request did not fail safely\n", stderr);
    fail_allocation = 0;
    XML_ParserFree(parser);
    PyMem_SetAllocator(PYMEM_DOMAIN_MEM, &pymem);
    Py_Finalize();
    return 28;
  }
  fail_allocation = 0;
  void *buffer = XML_GetBuffer(parser, 0);
  if (buffer == NULL || !is_pymem_allocation(buffer, 1)) {
    fputs("zero length XML_GetBuffer did not return owned storage\n", stderr);
    XML_ParserFree(parser);
    PyMem_SetAllocator(PYMEM_DOMAIN_MEM, &pymem);
    Py_Finalize();
    return 29;
  }

  const char document[] = "<root>ok</root>";
  buffer = XML_GetBuffer(parser, 8);
  if (buffer == NULL) {
    fputs("XML_GetBuffer failed\n", stderr);
    XML_ParserFree(parser);
    PyMem_SetAllocator(PYMEM_DOMAIN_MEM, &pymem);
    Py_Finalize();
    return 11;
  }
  if (!is_pymem_allocation(buffer, 8)) {
    fputs("XML_GetBuffer returned storage outside the supplied allocator\n",
          stderr);
    XML_ParserFree(parser);
    PyMem_SetAllocator(PYMEM_DOMAIN_MEM, &pymem);
    Py_Finalize();
    return 20;
  }
  buffer = XML_GetBuffer(parser, 4096);
  if (buffer == NULL || !is_pymem_allocation(buffer, 4096)) {
    fputs("XML_GetBuffer resize escaped the supplied allocator\n", stderr);
    XML_ParserFree(parser);
    PyMem_SetAllocator(PYMEM_DOMAIN_MEM, &pymem);
    Py_Finalize();
    return 21;
  }
  fail_realloc_pointer = buffer;
  fail_realloc = 1;
  if (XML_GetBuffer(parser, 1048576) != NULL ||
      XML_GetErrorCode(parser) != XML_ERROR_NO_MEMORY ||
      !is_pymem_allocation(buffer, 4096)) {
    fputs("failed XML_GetBuffer resize lost or replaced the old buffer\n", stderr);
    fail_realloc = 0;
    XML_ParserFree(parser);
    PyMem_SetAllocator(PYMEM_DOMAIN_MEM, &pymem);
    Py_Finalize();
    return 22;
  }
  fail_realloc = 0;
  fail_realloc_pointer = NULL;

  memcpy(buffer, document, sizeof(document) - 1);
  if (XML_ParseBuffer(parser, (int)(sizeof(document) - 1), XML_TRUE) !=
      XML_STATUS_OK) {
    fputs("XML_ParseBuffer rejected a valid document\n", stderr);
    XML_ParserFree(parser);
    PyMem_SetAllocator(PYMEM_DOMAIN_MEM, &pymem);
    Py_Finalize();
    return 12;
  }
  if (!XML_ParserReset(parser, NULL)) {
    fputs("XML_ParserReset failed\n", stderr);
    XML_ParserFree(parser);
    PyMem_SetAllocator(PYMEM_DOMAIN_MEM, &pymem);
    Py_Finalize();
    return 23;
  }
  buffer = XML_GetBuffer(parser, (int)(sizeof(document) - 1));
  if (buffer == NULL || !is_pymem_allocation(buffer, sizeof(document) - 1)) {
    fputs("XML_GetBuffer after reset escaped the supplied allocator\n", stderr);
    XML_ParserFree(parser);
    PyMem_SetAllocator(PYMEM_DOMAIN_MEM, &pymem);
    Py_Finalize();
    return 24;
  }
  memcpy(buffer, document, sizeof(document) - 1);
  if (XML_ParseBuffer(parser, (int)(sizeof(document) - 1), XML_TRUE) !=
      XML_STATUS_OK) {
    fputs("XML_ParseBuffer after reset rejected a valid document\n", stderr);
    XML_ParserFree(parser);
    PyMem_SetAllocator(PYMEM_DOMAIN_MEM, &pymem);
    Py_Finalize();
    return 25;
  }
  XML_ParserFree(parser);
  if (bad_free || allocation_count != baseline_allocations) {
    fprintf(stderr, "allocator cleanup failed: %zu outstanding blocks\n",
            allocation_count - baseline_allocations);
    PyMem_SetAllocator(PYMEM_DOMAIN_MEM, &pymem);
    Py_Finalize();
    return 13;
  }
  PyMem_SetAllocator(PYMEM_DOMAIN_MEM, &pymem);
  Py_Finalize();
  puts("XML_GetBuffer storage and parser cleanup use the supplied allocator");
  return 0;
}
