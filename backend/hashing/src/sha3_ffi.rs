use std::alloc::{alloc, dealloc, Layout};
use std::ffi::c_void;
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::{ptr, slice};

use graviola::hashing::sha3::{
    Sha3_224Context, Sha3_256Context, Sha3_384Context, Sha3_512Context,
    Shake128, Shake128Context, Shake256, Shake256Context,
};

#[derive(Clone)]
enum State {
    Sha3_224(Sha3_224Context),
    Sha3_256(Sha3_256Context),
    Sha3_384(Sha3_384Context),
    Sha3_512(Sha3_512Context),
    Shake128(Shake128Context),
    Shake256(Shake256Context),
}

impl State {
    fn update(&mut self, data: &[u8]) {
        match self {
            Self::Sha3_224(context) => context.update(data),
            Self::Sha3_256(context) => context.update(data),
            Self::Sha3_384(context) => context.update(data),
            Self::Sha3_512(context) => context.update(data),
            Self::Shake128(context) => context.update(data),
            Self::Shake256(context) => context.update(data),
        }
    }

    fn digest(&self, out: &mut [u8; 64]) -> usize {
        match self {
            Self::Sha3_224(context) => { out[..28].copy_from_slice(&context.clone().finish()); 28 }
            Self::Sha3_256(context) => { out[..32].copy_from_slice(&context.clone().finish()); 32 }
            Self::Sha3_384(context) => { out[..48].copy_from_slice(&context.clone().finish()); 48 }
            Self::Sha3_512(context) => { out.copy_from_slice(&context.clone().finish()); 64 }
            Self::Shake128(_) | Self::Shake256(_) => unreachable!(),
        }
    }

    fn shake_reader(&self) -> ShakeReader {
        match self {
            Self::Shake128(context) => ShakeReader::Shake128(context.clone().into_reader()),
            Self::Shake256(context) => ShakeReader::Shake256(context.clone().into_reader()),
            _ => unreachable!(),
        }
    }
}

enum ShakeReader {
    Shake128(Shake128),
    Shake256(Shake256),
}

impl ShakeReader {
    fn read(&mut self, out: &mut [u8]) {
        match self {
            Self::Shake128(reader) => reader.read(out),
            Self::Shake256(reader) => reader.read(out),
        }
    }
}

fn ffi<T>(operation: impl FnOnce() -> T) -> T {
    catch_unwind(AssertUnwindSafe(operation)).unwrap_or_else(|_| std::process::abort())
}

fn allocate(state: State) -> *mut c_void {
    // SAFETY: The layout is nonzero and valid for State.
    let memory = unsafe { alloc(Layout::new::<State>()) }.cast::<State>();
    if !memory.is_null() {
        // SAFETY: The allocation has space and alignment for one State and is uninitialized.
        unsafe { memory.write(state) };
    }
    memory.cast()
}

#[unsafe(no_mangle)]
pub extern "C" fn python_graviola_sha3_new(bits: u32) -> *mut c_void {
    ffi(|| {
        let state = match bits {
            224 => State::Sha3_224(Sha3_224Context::new()),
            256 => State::Sha3_256(Sha3_256Context::new()),
            384 => State::Sha3_384(Sha3_384Context::new()),
            512 => State::Sha3_512(Sha3_512Context::new()),
            _ => return ptr::null_mut(),
        };
        allocate(state)
    })
}

/// Create a SHAKE state, returning null for an unsupported size or allocation failure.
#[unsafe(no_mangle)]
pub extern "C" fn python_graviola_shake_new(bits: u32) -> *mut c_void {
    ffi(|| {
        let state = match bits {
            128 => State::Shake128(Shake128Context::new()),
            256 => State::Shake256(Shake256Context::new()),
            _ => return ptr::null_mut(),
        };
        allocate(state)
    })
}

/// # Safety
/// `state` must point to a live state created by this API, with no concurrent mutation.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn python_graviola_sha3_copy(state: *const c_void) -> *mut c_void {
    ffi(|| {
        // SAFETY: The caller guarantees that state is live and not being mutated.
        allocate(unsafe { &*state.cast::<State>() }.clone())
    })
}

/// # Safety
/// `state` must be null or an exclusively owned state created by this API.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn python_graviola_sha3_free(state: *mut c_void) {
    ffi(|| {
        if !state.is_null() {
            // SAFETY: The caller transfers ownership of a live State allocated by this API.
            unsafe { ptr::drop_in_place(state.cast::<State>()) };
            // SAFETY: The State was allocated with this layout and was just dropped.
            unsafe { dealloc(state.cast(), Layout::new::<State>()) };
        }
    });
}

/// # Safety
/// `state` must be live and exclusively borrowed. `data` must be readable for `len` bytes,
/// disjoint from state, and `len` must not exceed `isize::MAX`.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn python_graviola_sha3_update(state: *mut c_void, data: *const u8, len: usize) {
    ffi(|| {
        let data = if len == 0 { &[] } else {
            // SAFETY: The caller provides a readable byte buffer of the specified length.
            unsafe { slice::from_raw_parts(data, len) }
        };
        // SAFETY: The caller provides exclusive access to a live State disjoint from data.
        unsafe { &mut *state.cast::<State>() }.update(data);
    });
}

/// # Safety
/// `state` must be live and not concurrently mutated. `out` must be writable for the
/// algorithm's digest length and disjoint from state.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn python_graviola_sha3_digest(state: *const c_void, out: *mut u8) {
    ffi(|| {
        let mut digest = [0u8; 64];
        // SAFETY: The caller guarantees that state is live and not being mutated.
        let len = unsafe { &*state.cast::<State>() }.digest(&mut digest);
        // SAFETY: The caller provides writable space for this digest, disjoint from state.
        unsafe { ptr::copy_nonoverlapping(digest.as_ptr(), out, len) };
    });
}

/// # Safety
/// `state` must be a live SHAKE state with no concurrent mutation. `out` must be writable
/// for `len` bytes and disjoint from state; `len` must not exceed `isize::MAX`.
/// The output need not be initialized and may be null when `len` is zero.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn python_graviola_shake_squeeze(state: *const c_void, out: *mut u8, len: usize) {
    ffi(|| {
        // SAFETY: The caller guarantees that state is live and not being mutated.
        let mut reader = unsafe { &*state.cast::<State>() }.shake_reader();
        let mut buffer = [0u8; 1024];
        let mut offset = 0;
        while offset < len {
            let chunk_len = (len - offset).min(buffer.len());
            reader.read(&mut buffer[..chunk_len]);
            // SAFETY: The caller provides writable space for all `len` bytes, and offset is in bounds.
            let destination = unsafe { out.add(offset) };
            // SAFETY: The initialized chunk and caller-provided destination are disjoint and valid.
            unsafe { ptr::copy_nonoverlapping(buffer.as_ptr(), destination, chunk_len) };
            offset += chunk_len;
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn clone_and_digest_do_not_change_the_source() {
        for bits in [224, 256, 384, 512] {
            let original = python_graviola_sha3_new(bits);
            assert!(!original.is_null());
            // SAFETY: Both handles are live, exclusively owned and the byte buffers remain valid.
            unsafe {
                python_graviola_sha3_update(original, ptr::null(), 0);
                python_graviola_sha3_update(original, b"a".as_ptr(), 1);
                let copy = python_graviola_sha3_copy(original);
                assert!(!copy.is_null());
                let mut before = [0; 64];
                let mut after = [0; 64];
                python_graviola_sha3_digest(original, before.as_mut_ptr());
                python_graviola_sha3_update(copy, b"b".as_ptr(), 1);
                python_graviola_sha3_digest(original, after.as_mut_ptr());
                assert_eq!(before, after);
                python_graviola_sha3_digest(copy, after.as_mut_ptr());
                assert_ne!(before, after);
                python_graviola_sha3_free(copy);
                python_graviola_sha3_free(original);
            }
        }
        assert!(python_graviola_sha3_new(0).is_null());
    }

    #[test]
    fn shake_squeeze_is_repeatable_and_copies_are_independent() {
        for bits in [128, 256] {
            let original = python_graviola_shake_new(bits);
            assert!(!original.is_null());
            // SAFETY: Both handles are live and exclusively owned, and the buffers are valid.
            unsafe {
                python_graviola_sha3_update(original, b"abc".as_ptr(), 3);
                let copy = python_graviola_sha3_copy(original);
                assert!(!copy.is_null());
                let mut first = [0; 337];
                let mut repeated = [0; 337];
                python_graviola_shake_squeeze(original, ptr::null_mut(), 0);
                python_graviola_shake_squeeze(original, first.as_mut_ptr(), first.len());
                python_graviola_shake_squeeze(original, repeated.as_mut_ptr(), repeated.len());
                assert_eq!(first, repeated);
                python_graviola_sha3_update(copy, b"!".as_ptr(), 1);
                python_graviola_shake_squeeze(copy, repeated.as_mut_ptr(), repeated.len());
                assert_ne!(first, repeated);
                python_graviola_shake_squeeze(original, repeated.as_mut_ptr(), repeated.len());
                assert_eq!(first, repeated);
                python_graviola_sha3_free(copy);
                python_graviola_sha3_free(original);
            }
        }
        assert!(python_graviola_shake_new(0).is_null());
    }

    #[test]
    fn shake_squeeze_initializes_uninitialized_output() {
        for bits in [128, 256] {
            let state = python_graviola_shake_new(bits);
            assert!(!state.is_null());
            let mut output = std::mem::MaybeUninit::<[u8; 2051]>::uninit();
            let mut expected = [0u8; 2051];
            // SAFETY: The state is live and exclusively owned; the input is valid for three bytes.
            unsafe { python_graviola_sha3_update(state, b"abc".as_ptr(), 3) };
            // SAFETY: A null output is allowed for a zero-length request.
            unsafe { python_graviola_shake_squeeze(state, ptr::null_mut(), 0) };
            // SAFETY: The output allocation is writable for all 2051 bytes.
            unsafe { python_graviola_shake_squeeze(state, output.as_mut_ptr().cast(), expected.len()) };
            // SAFETY: The expected buffer is writable for its full length and disjoint from state.
            unsafe { python_graviola_shake_squeeze(state, expected.as_mut_ptr(), expected.len()) };
            // SAFETY: The squeeze operation initialized every byte of the output.
            assert_eq!(unsafe { output.assume_init() }, expected);
            // SAFETY: The state is live and exclusively owned.
            unsafe { python_graviola_sha3_free(state) };
        }
    }
}
