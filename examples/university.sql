CREATE TABLE Department (department_id INTEGER PRIMARY KEY, department_name TEXT NOT NULL UNIQUE);
CREATE TABLE Student (student_id INTEGER PRIMARY KEY, student_name TEXT NOT NULL, email TEXT NOT NULL UNIQUE, department_id INTEGER NOT NULL REFERENCES Department(department_id));
CREATE TABLE Course (course_id INTEGER PRIMARY KEY, course_name TEXT NOT NULL, department_id INTEGER NOT NULL REFERENCES Department(department_id));
CREATE TABLE Enrollment (student_id INTEGER NOT NULL REFERENCES Student(student_id), course_id INTEGER NOT NULL REFERENCES Course(course_id), semester INTEGER NOT NULL, marks INTEGER, grade TEXT, PRIMARY KEY(student_id,course_id,semester));
INSERT INTO Department VALUES (1,'Computer Science'),(2,'Electronics');
INSERT INTO Student VALUES (101,'Ananya','ananya@example.com',1),(102,'Rahul','rahul@example.com',1),(103,'Priya','priya@example.com',2);
INSERT INTO Course VALUES (201,'Database Systems',1),(202,'Digital Electronics',2);
INSERT INTO Enrollment VALUES (101,201,1,92,'A'),(102,201,1,85,'B'),(103,202,1,92,'A'),(101,202,2,85,'B');
