// No @vecdsl/driver import: the prepare( form does not apply, the tag and the marker do.
const a = db.prepare("script not_detected");
const b = vecdsl`script tag_without_import`;
