def migrate(cr, version):
    if not version:
        return
    cr.execute("""
        UPDATE gumijus_dataset
           SET status_proses = COALESCE(status_proses, 'mentah'),
               is_merged = COALESCE(is_merged, FALSE)
    """)
