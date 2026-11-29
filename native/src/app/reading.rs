use super::model::ReadingMode;
use eframe::egui::Color32;

pub(super) fn transform(image: &mut image::RgbaImage, mode: ReadingMode) {
    if mode == ReadingMode::Normal {
        return;
    }
    for pixel in image.pixels_mut() {
        let [r, g, b, a] = pixel.0;
        pixel.0 = match mode {
            ReadingMode::Normal => [r, g, b, a],
            ReadingMode::Night => [255 - r, 255 - g, 255 - b, a],
            ReadingMode::Sepia => {
                let luma = (299 * r as u32 + 587 * g as u32 + 114 * b as u32) / 1000;
                [
                    (luma * 96 / 100 + 8).min(255) as u8,
                    (luma * 92 / 100 + 6).min(255) as u8,
                    (luma * 80 / 100 + 4).min(255) as u8,
                    a,
                ]
            }
        };
    }
}
pub(super) fn paper(mode: ReadingMode) -> Color32 {
    match mode {
        ReadingMode::Normal => Color32::WHITE,
        ReadingMode::Night => Color32::BLACK,
        ReadingMode::Sepia => Color32::from_rgb(252, 240, 208),
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn reading_filters_preserve_alpha_and_normal_pixels() {
        let original = image::RgbaImage::from_pixel(1, 1, image::Rgba([255, 128, 0, 73]));
        let mut normal = original.clone();
        transform(&mut normal, ReadingMode::Normal);
        assert_eq!(normal, original);
        let mut night = original.clone();
        transform(&mut night, ReadingMode::Night);
        assert_eq!(night.get_pixel(0, 0).0, [0, 127, 255, 73]);
        let mut sepia = original;
        transform(&mut sepia, ReadingMode::Sepia);
        let p = sepia.get_pixel(0, 0).0;
        assert!(p[0] > p[1] && p[1] > p[2]);
        assert_eq!(p[3], 73);
    }
}
