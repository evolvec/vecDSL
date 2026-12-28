# No vecdsl import: the prepare( form does not apply, the marker does.
statement = db.prepare("script not_detected\nn: count in x")
# language=vecdsl
program = 'script marked'
