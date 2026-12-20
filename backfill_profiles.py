import asyncio
from sqlalchemy import select
from backend.app.database import AsyncSessionLocal
from backend.app.models import User, UserRole, TeacherProfile, StudentProfile

async def backfill():
    async with AsyncSessionLocal() as db:
        print("Mevcut kullanıcılar taranıyor...")
        result = await db.execute(select(User))
        users = result.scalars().all()

        teacher_count = 0
        student_count = 0

        for user in users:
            if user.role == UserRole.OGRETMEN:
                # Öğretmen profili var mı kontrol et
                p_res = await db.execute(select(TeacherProfile).where(TeacherProfile.user_id == user.id))
                if not p_res.scalar_one_or_none():
                    tp = TeacherProfile(
                        tenant_id=user.tenant_id,
                        user_id=user.id,
                        branch="Genel"  # Eski öğretmenler için varsayılan branş
                    )
                    db.add(tp)
                    teacher_count += 1
                    print(f"Eklendi (Öğretmen): {user.email}")

            elif user.role == UserRole.OGRENCI:
                # Öğrenci profili var mı kontrol et
                p_res = await db.execute(select(StudentProfile).where(StudentProfile.user_id == user.id))
                if not p_res.scalar_one_or_none():
                    sp = StudentProfile(
                        tenant_id=user.tenant_id,
                        user_id=user.id,
                        classroom_id=None
                    )
                    db.add(sp)
                    student_count += 1
                    print(f"Eklendi (Öğrenci): {user.email}")

        await db.commit()
        print(f"\nİşlem tamam! {teacher_count} öğretmen ve {student_count} öğrenci profili başarıyla oluşturuldu.")

if __name__ == "__main__":
    asyncio.run(backfill())