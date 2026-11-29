fn main() {
    println!("cargo:rerun-if-changed=../assets/app.ico");
    if std::env::var("CARGO_CFG_TARGET_OS").as_deref() == Ok("windows") {
        let mut resource = winresource::WindowsResource::new();
        resource
            .set_icon("../assets/app.ico")
            .set("ProductName", "PDF Studio")
            .set(
                "FileDescription",
                "PDF Studio — Rust frontend and Python PDF engine",
            )
            .set("ProductVersion", "2.0.0")
            .set("FileVersion", "2.0.0")
            .set("LegalCopyright", "PDF Studio contributors");
        if let Err(error) = resource.compile() {
            eprintln!("Cannot compile Windows executable resources: {error}");
            std::process::exit(1);
        }
    }
}
