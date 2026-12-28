class NoImport {
    Object a = db.prepare("script not_detected");
    String b = /* language=vecdsl */ "script marked";
}
