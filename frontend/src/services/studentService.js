import api from './api';

export const studentService = {
  // Tüm öğrencileri listele
  getAllStudents: async () => {
    const response = await api.get('/students'); // Backend route yapına göre güncellenebilir
    return response.data;
  },

  // Yeni öğrenci kaydet
  createStudent: async (studentData) => {
    const response = await api.post('/students', studentData);
    return response.data;
  },

  // Öğrenci detayını getir
  getStudentById: async (id) => {
    const response = await api.get(`/students/${id}`);
    return response.data;
  }
};