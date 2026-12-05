def migrate(cr, version):
    if not version:
        return
    cr.execute("""
        UPDATE gumijus_stok_harian
           SET tanggal_closing = COALESCE(tanggal_closing, write_date, create_date)
         WHERE status_closing = 'closing'
           AND tanggal_closing IS NULL
    """)
