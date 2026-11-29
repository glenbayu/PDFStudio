use super::model::ResizeHandle;
use std::collections::BTreeSet;

pub(super) fn handles(r: [f64; 4]) -> [(ResizeHandle, [f64; 2]); 8] {
    use ResizeHandle::*;
    let x = (r[0] + r[2]) / 2.0;
    let y = (r[1] + r[3]) / 2.0;
    [
        (NorthWest, [r[0], r[1]]),
        (North, [x, r[1]]),
        (NorthEast, [r[2], r[1]]),
        (East, [r[2], y]),
        (SouthEast, [r[2], r[3]]),
        (South, [x, r[3]]),
        (SouthWest, [r[0], r[3]]),
        (West, [r[0], y]),
    ]
}
pub(super) fn hit_handle(r: [f64; 4], point: [f64; 2], tolerance: f64) -> Option<ResizeHandle> {
    handles(r).into_iter().find_map(|(handle, p)| {
        ((p[0] - point[0]).abs() <= tolerance && (p[1] - point[1]).abs() <= tolerance)
            .then_some(handle)
    })
}
pub(super) fn resize(
    mut rect: [f64; 4],
    handle: ResizeHandle,
    dx: f64,
    dy: f64,
    min: f64,
) -> [f64; 4] {
    use ResizeHandle::*;
    if matches!(handle, NorthWest | West | SouthWest) {
        rect[0] = (rect[0] + dx).min(rect[2] - min);
    }
    if matches!(handle, NorthWest | North | NorthEast) {
        rect[1] = (rect[1] + dy).min(rect[3] - min);
    }
    if matches!(handle, NorthEast | East | SouthEast) {
        rect[2] = (rect[2] + dx).max(rect[0] + min);
    }
    if matches!(handle, SouthWest | South | SouthEast) {
        rect[3] = (rect[3] + dy).max(rect[1] + min);
    }
    rect
}
pub(super) fn select_pages(
    selected: &mut BTreeSet<usize>,
    anchor: &mut Option<usize>,
    page: usize,
    command: bool,
    shift: bool,
) {
    if shift {
        let first = anchor.unwrap_or(page);
        if !command {
            selected.clear();
        }
        selected.extend(first.min(page)..=first.max(page));
        if anchor.is_none() {
            *anchor = Some(first);
        }
    } else if command {
        if !selected.insert(page) {
            selected.remove(&page);
        }
        *anchor = Some(page);
    } else {
        selected.clear();
        selected.insert(page);
        *anchor = Some(page);
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn eight_handles_preserve_opposite_edges() {
        let r = [10.0, 20.0, 110.0, 220.0];
        for (handle, p) in handles(r) {
            assert_eq!(hit_handle(r, p, 1.0), Some(handle));
            let moved = resize(r, handle, 5.0, 7.0, 2.0);
            assert!(moved[2] - moved[0] >= 2.0 && moved[3] - moved[1] >= 2.0);
        }
        assert_eq!(
            resize(r, ResizeHandle::NorthWest, 500.0, 500.0, 2.0),
            [108.0, 218.0, 110.0, 220.0]
        );
        assert_eq!(
            resize(r, ResizeHandle::East, 5.0, 7.0, 2.0),
            [10.0, 20.0, 115.0, 220.0]
        );
        assert_eq!(
            resize(r, ResizeHandle::South, 5.0, 7.0, 2.0),
            [10.0, 20.0, 110.0, 227.0]
        );
    }
    #[test]
    fn plain_control_and_shift_page_selection() {
        let mut pages = BTreeSet::new();
        let mut anchor = None;
        select_pages(&mut pages, &mut anchor, 2, false, false);
        assert_eq!(pages, BTreeSet::from([2]));
        select_pages(&mut pages, &mut anchor, 5, false, true);
        assert_eq!(pages, BTreeSet::from([2, 3, 4, 5]));
        select_pages(&mut pages, &mut anchor, 3, true, false);
        assert_eq!(pages, BTreeSet::from([2, 4, 5]));
        select_pages(&mut pages, &mut anchor, 0, true, true);
        assert_eq!(pages, BTreeSet::from([0, 1, 2, 3, 4, 5]));
        select_pages(&mut pages, &mut anchor, 8, false, false);
        assert_eq!(pages, BTreeSet::from([8]));
    }
}
