"""Script temporal para probar la conexion Firebase."""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(__file__), ".env"), override=True)

from services.firebase_service import test_connection, _get_db_url

print(f"DATABASE_URL: {_get_db_url()}")
ok = test_connection()
print(f"Conexion Firebase: {'OK' if ok else 'FALLO'}")

if not ok:
    print("\n--- SOLUCION ---")
    print("1. Ir a: https://console.firebase.google.com/project/mentor-ai-aa58f/database")
    print("2. Hacer clic en 'Reglas' (Rules tab)")
    print("3. Reemplazar el contenido con:")
    print('   {')
    print('     "rules": {')
    print('       ".read": true,')
    print('       ".write": true')
    print('     }')
    print('   }')
    print("4. Hacer clic en 'Publicar'")
    print("5. Volver a ejecutar: python db/seed_courses.py")
