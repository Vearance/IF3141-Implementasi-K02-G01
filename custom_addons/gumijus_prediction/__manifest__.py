{
    'name': 'Gumijus Prediction and Operations',
    'version': '17.0.1.3.0',
    'summary': 'Layar operasional dan prediksi kebutuhan bahan baku Gumijus',
    'description': 'Modul pendukung sistem informasi Gumijus: autentikasi & pembatasan akses peran/cabang, stok harian, rekapitulasi & ekspor stok, impor dataset, prediksi, rekomendasi, dashboard, evaluasi, dan pelatihan model.',
    'author': 'IF3141 - Kelompok 01 K02',
    'license': 'LGPL-3',
    'depends': ['base', 'web', 'stock', 'mrp'],
    'data': [
        'security/gumijus_security.xml',
        'security/ir.model.access.csv',
        'views/stok_views.xml',
        'views/import_dataset_views.xml',
        'views/pengolahan_dataset_views.xml',
        'views/prediksi_views.xml',
        'views/evaluasi_pelatihan_views.xml',
        'views/dashboard_views.xml',
        'views/akses_login_views.xml',
        'views/menu_views.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'gumijus_prediction/static/src/js/dashboard.js',
            'gumijus_prediction/static/src/xml/dashboard.xml',
            'gumijus_prediction/static/src/scss/dashboard.scss',
        ],
        'web.assets_frontend': [
            'gumijus_prediction/static/src/scss/login.scss',
        ],
    },
    'post_init_hook': 'post_init_hook',
    'installable': True,
    'application': True,
}
