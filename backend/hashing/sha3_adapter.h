#ifndef Py_BUILD_CORE_BUILTIN
#define Py_BUILD_CORE_MODULE 1
#endif
#include "Python.h"
#include "_hacl/Hacl_Hash_SHA3.h"

typedef struct GraviolaSha3 GraviolaSha3;
extern GraviolaSha3 *python_graviola_sha3_new(uint32_t bits);
extern GraviolaSha3 *python_graviola_sha3_copy(const GraviolaSha3 *state);
extern void python_graviola_sha3_free(GraviolaSha3 *state);
extern void python_graviola_sha3_update(GraviolaSha3 *state, const uint8_t *data, size_t len);
extern void python_graviola_sha3_digest(const GraviolaSha3 *state, uint8_t *out);

typedef struct {
    Hacl_Hash_SHA3_state_t *shake;
    GraviolaSha3 *sha3;
    uint32_t bits;
} PythonSha3State;

static PythonSha3State *python_sha3_new(Spec_Hash_Definitions_hash_alg algorithm) {
    PythonSha3State *state = PyMem_RawCalloc(1, sizeof(*state));
    if (state == NULL) return NULL;
    switch (algorithm) {
        case Spec_Hash_Definitions_SHA3_224: state->bits = 224; break;
        case Spec_Hash_Definitions_SHA3_256: state->bits = 256; break;
        case Spec_Hash_Definitions_SHA3_384: state->bits = 384; break;
        case Spec_Hash_Definitions_SHA3_512: state->bits = 512; break;
        case Spec_Hash_Definitions_Shake128:
        case Spec_Hash_Definitions_Shake256:
            state->shake = Hacl_Hash_SHA3_malloc(algorithm);
            if (state->shake == NULL) { PyMem_RawFree(state); return NULL; }
            return state;
        default: PyMem_RawFree(state); return NULL;
    }
    state->sha3 = python_graviola_sha3_new(state->bits);
    if (state->sha3 == NULL) { PyMem_RawFree(state); return NULL; }
    return state;
}

static void python_sha3_free(PythonSha3State *state) {
    if (state->shake != NULL) Hacl_Hash_SHA3_free(state->shake);
    if (state->sha3 != NULL) python_graviola_sha3_free(state->sha3);
    PyMem_RawFree(state);
}

static PythonSha3State *python_sha3_copy(PythonSha3State *state) {
    PythonSha3State *copy = PyMem_RawCalloc(1, sizeof(*copy));
    if (copy == NULL) return NULL;
    copy->bits = state->bits;
    if (state->shake != NULL) {
        copy->shake = Hacl_Hash_SHA3_copy(state->shake);
        if (copy->shake == NULL) { PyMem_RawFree(copy); return NULL; }
    } else {
        copy->sha3 = python_graviola_sha3_copy(state->sha3);
        if (copy->sha3 == NULL) { PyMem_RawFree(copy); return NULL; }
    }
    return copy;
}

static Hacl_Streaming_Types_error_code python_sha3_update(PythonSha3State *state, uint8_t *data, uint32_t len) {
    if (state->shake != NULL) return Hacl_Hash_SHA3_update(state->shake, data, len);
    python_graviola_sha3_update(state->sha3, data, len);
    return Hacl_Streaming_Types_Success;
}

static Hacl_Streaming_Types_error_code python_sha3_digest(PythonSha3State *state, uint8_t *out) {
    python_graviola_sha3_digest(state->sha3, out);
    return Hacl_Streaming_Types_Success;
}

static Hacl_Streaming_Types_error_code python_sha3_squeeze(PythonSha3State *state, uint8_t *out, uint32_t len) {
    return Hacl_Hash_SHA3_squeeze(state->shake, out, len);
}

static bool python_sha3_is_shake(PythonSha3State *state) { return state->shake != NULL; }
static uint32_t python_sha3_hash_len(PythonSha3State *state) { return state->bits / 8; }
static uint32_t python_sha3_block_len(PythonSha3State *state) {
    return state->shake != NULL ? Hacl_Hash_SHA3_block_len(state->shake) : (1600 - 2 * state->bits) / 8;
}

#undef Hacl_Hash_SHA3_malloc
#undef Hacl_Hash_SHA3_free
#undef Hacl_Hash_SHA3_copy
#undef Hacl_Hash_SHA3_update
#undef Hacl_Hash_SHA3_digest
#undef Hacl_Hash_SHA3_squeeze
#undef Hacl_Hash_SHA3_block_len
#undef Hacl_Hash_SHA3_hash_len
#undef Hacl_Hash_SHA3_is_shake
#define Hacl_Hash_SHA3_state_t PythonSha3State
#define Hacl_Hash_SHA3_malloc python_sha3_new
#define Hacl_Hash_SHA3_free python_sha3_free
#define Hacl_Hash_SHA3_copy python_sha3_copy
#define Hacl_Hash_SHA3_update python_sha3_update
#define Hacl_Hash_SHA3_digest python_sha3_digest
#define Hacl_Hash_SHA3_squeeze python_sha3_squeeze
#define Hacl_Hash_SHA3_block_len python_sha3_block_len
#define Hacl_Hash_SHA3_hash_len python_sha3_hash_len
#define Hacl_Hash_SHA3_is_shake python_sha3_is_shake
