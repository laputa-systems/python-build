pub const ROLE_OTHER: u8 = 0;
pub const ROLE_INIT_CALL: u8 = 1;
pub const ROLE_SAVE_RETURN_OFFSET: u8 = 2;
pub const ROLE_PUSH_FRAME: u8 = 3;
pub const ROLE_RETURN_VALUE: u8 = 4;
pub const ROLE_CHECK_STACK_SPACE: u8 = 5;
pub const ROLE_TIER2_RESUME_CHECK: u8 = 6;
pub const ROLE_CHECK_RECURSION: u8 = 7;
pub const ROLE_TERMINATOR: u8 = 8;
pub const ROLE_NOP: u8 = 9;
pub const ROLE_ENTRY_GUARD: u8 = 10;

pub const HAZARD_ESCAPES: u8 = 1;
pub const HAZARD_ERROR: u8 = 2;
pub const HAZARD_PERIODIC: u8 = 4;
pub const HAZARD_EVAL_BREAK: u8 = 8;

pub const INLINE_KEEP: u8 = 0;
pub const INLINE_INIT_CALL: u8 = 1;
pub const INLINE_PUSH_FRAME: u8 = 2;
pub const INLINE_RETURN_VALUE: u8 = 3;
pub const INLINE_MARK_STACK_CHECK: u8 = 4;
pub const INLINE_MARK_RESUME_CHECK: u8 = 5;

const BODY_HAZARDS: u8 =
    HAZARD_ESCAPES | HAZARD_ERROR | HAZARD_PERIODIC | HAZARD_EVAL_BREAK;

#[repr(C)]
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct JitInlineUop {
    pub role: u8,
    pub hazards: u8,
}

fn is_call_head(uops: &[JitInlineUop], i: usize) -> bool {
    i > 0
        && uops[i - 1].role == ROLE_CHECK_RECURSION
        && uops[i].role == ROLE_INIT_CALL
        && uops.get(i + 1).is_some_and(|u| u.role == ROLE_SAVE_RETURN_OFFSET)
        && uops.get(i + 2).is_some_and(|u| u.role == ROLE_PUSH_FRAME)
}

fn stack_check_before(uops: &[JitInlineUop], init: usize) -> Option<usize> {
    let stop = init.saturating_sub(8);
    for j in (stop..init).rev() {
        match uops[j].role {
            ROLE_CHECK_STACK_SPACE => return Some(j),
            ROLE_OTHER | ROLE_NOP | ROLE_CHECK_RECURSION => {}
            _ => return None,
        }
    }
    None
}

fn resume_check_after_push(uops: &[JitInlineUop], push: usize, ret: usize) -> Option<usize> {
    for j in push + 1..ret.min(push + 10) {
        match uops[j].role {
            ROLE_NOP | ROLE_ENTRY_GUARD => {}
            ROLE_TIER2_RESUME_CHECK => return Some(j),
            _ => return None,
        }
    }
    None
}

fn eligible_return(uops: &[JitInlineUop], start: usize) -> Option<usize> {
    let mut at_entry = true;
    let mut resume_seen = false;
    for (k, uop) in uops.iter().enumerate().skip(start) {
        match uop.role {
            ROLE_RETURN_VALUE => return Some(k),
            ROLE_PUSH_FRAME | ROLE_INIT_CALL | ROLE_TERMINATOR => return None,
            ROLE_NOP | ROLE_ENTRY_GUARD => {}
            ROLE_TIER2_RESUME_CHECK if at_entry && !resume_seen => {
                resume_seen = true;
                at_entry = false;
            }
            ROLE_TIER2_RESUME_CHECK => return None,
            _ if uop.hazards & BODY_HAZARDS != 0 => return None,
            _ => at_entry = false,
        }
    }
    None
}

pub fn plan_inlining(uops: &[JitInlineUop], actions: &mut [u8]) -> usize {
    assert_eq!(uops.len(), actions.len());
    actions.fill(INLINE_KEEP);
    let mut sites = 0;
    let mut i = 0;
    while i < uops.len() {
        if is_call_head(uops, i) {
            if let Some(ret) = eligible_return(uops, i + 3) {
                actions[i] = INLINE_INIT_CALL;
                actions[i + 2] = INLINE_PUSH_FRAME;
                actions[ret] = INLINE_RETURN_VALUE;
                if let Some(check) = stack_check_before(uops, i) {
                    actions[check] = INLINE_MARK_STACK_CHECK;
                }
                if let Some(resume) = resume_check_after_push(uops, i + 2, ret) {
                    actions[resume] = INLINE_MARK_RESUME_CHECK;
                }
                sites += 1;
                i = ret + 1;
                continue;
            }
        }
        i += 1;
    }
    sites
}

#[cfg(test)]
mod tests {
    use super::*;

    fn u(role: u8) -> JitInlineUop {
        JitInlineUop { role, hazards: 0 }
    }

    fn call_head() -> Vec<JitInlineUop> {
        vec![
            u(ROLE_CHECK_RECURSION),
            u(ROLE_INIT_CALL),
            u(ROLE_SAVE_RETURN_OFFSET),
            u(ROLE_PUSH_FRAME),
            u(ROLE_TIER2_RESUME_CHECK),
            u(ROLE_OTHER),
            u(ROLE_RETURN_VALUE),
        ]
    }

    #[test]
    fn a_clean_leaf_call_is_elided_with_its_checks() {
        let uops = call_head();
        let mut actions = vec![7; uops.len()];
        assert_eq!(plan_inlining(&uops, &mut actions), 1);
        assert_eq!(
            actions,
            vec![
                INLINE_KEEP,
                INLINE_INIT_CALL,
                INLINE_KEEP,
                INLINE_PUSH_FRAME,
                INLINE_MARK_RESUME_CHECK,
                INLINE_KEEP,
                INLINE_RETURN_VALUE,
            ]
        );
    }

    #[test]
    fn the_stack_check_before_the_call_is_removed() {
        let mut uops = vec![u(ROLE_CHECK_STACK_SPACE)];
        uops.extend(call_head());
        let mut actions = vec![7; uops.len()];
        assert_eq!(plan_inlining(&uops, &mut actions), 1);
        assert_eq!(actions[0], INLINE_MARK_STACK_CHECK);
        assert_eq!(actions[2], INLINE_INIT_CALL);
    }

    #[test]
    fn an_escaping_body_is_not_elided() {
        let mut uops = call_head();
        uops[5].hazards = HAZARD_ESCAPES;
        let mut actions = vec![7; uops.len()];
        assert_eq!(plan_inlining(&uops, &mut actions), 0);
        assert!(actions.iter().all(|a| *a == INLINE_KEEP));
    }

    #[test]
    fn an_error_body_is_not_elided() {
        let mut uops = call_head();
        uops[5].hazards = HAZARD_ERROR;
        let mut actions = vec![7; uops.len()];
        assert_eq!(plan_inlining(&uops, &mut actions), 0);
    }

    #[test]
    fn a_nested_call_is_not_elided_but_the_inner_call_is() {
        let mut uops = vec![
            u(ROLE_CHECK_RECURSION),
            u(ROLE_INIT_CALL),
            u(ROLE_SAVE_RETURN_OFFSET),
            u(ROLE_PUSH_FRAME),
            u(ROLE_CHECK_RECURSION),
            u(ROLE_INIT_CALL),
            u(ROLE_SAVE_RETURN_OFFSET),
            u(ROLE_PUSH_FRAME),
            u(ROLE_OTHER),
            u(ROLE_RETURN_VALUE),
            u(ROLE_RETURN_VALUE),
        ];
        let mut actions = vec![7; uops.len()];
        assert_eq!(plan_inlining(&uops, &mut actions), 1);
        assert_eq!(actions[1], INLINE_KEEP);
        assert_eq!(actions[5], INLINE_INIT_CALL);
        assert_eq!(actions[7], INLINE_PUSH_FRAME);
        assert_eq!(actions[9], INLINE_RETURN_VALUE);
        assert_eq!(actions[10], INLINE_KEEP);
    }

    #[test]
    fn nops_before_the_entry_resume_check_are_allowed() {
        let mut uops = call_head();
        for _ in 0..4 {
            uops.insert(4, u(ROLE_NOP));
        }
        let mut actions = vec![7; uops.len()];
        assert_eq!(plan_inlining(&uops, &mut actions), 1);
        assert_eq!(actions[4 + 4], INLINE_MARK_RESUME_CHECK);
    }

    #[test]
    fn an_entry_guard_before_the_resume_check_is_allowed() {
        let mut uops = call_head();
        uops.insert(4, u(ROLE_ENTRY_GUARD));
        let mut actions = vec![7; uops.len()];
        assert_eq!(plan_inlining(&uops, &mut actions), 1);
        assert_eq!(actions[5], INLINE_MARK_RESUME_CHECK);
    }

    #[test]
    fn a_resume_check_after_callee_code_is_not_treated_as_the_entry_check() {
        let uops = vec![
            u(ROLE_CHECK_RECURSION),
            u(ROLE_INIT_CALL),
            u(ROLE_SAVE_RETURN_OFFSET),
            u(ROLE_PUSH_FRAME),
            u(ROLE_OTHER),
            u(ROLE_TIER2_RESUME_CHECK),
            u(ROLE_RETURN_VALUE),
        ];
        let mut actions = vec![7; uops.len()];
        assert_eq!(plan_inlining(&uops, &mut actions), 0);
    }

    #[test]
    fn an_unterminated_call_is_not_elided() {
        let uops = vec![
            u(ROLE_CHECK_RECURSION),
            u(ROLE_INIT_CALL),
            u(ROLE_SAVE_RETURN_OFFSET),
            u(ROLE_PUSH_FRAME),
            u(ROLE_OTHER),
            u(ROLE_TERMINATOR),
        ];
        let mut actions = vec![7; uops.len()];
        assert_eq!(plan_inlining(&uops, &mut actions), 0);
    }

    #[test]
    fn a_second_resume_check_rejects_the_body() {
        let mut uops = call_head();
        uops.insert(6, u(ROLE_TIER2_RESUME_CHECK));
        let mut actions = vec![7; uops.len()];
        assert_eq!(plan_inlining(&uops, &mut actions), 0);
    }

    #[test]
    fn a_call_without_the_recursion_check_is_not_elided() {
        let mut uops = call_head();
        uops[0] = u(ROLE_OTHER);
        let mut actions = vec![7; uops.len()];
        assert_eq!(plan_inlining(&uops, &mut actions), 0);
    }
}
