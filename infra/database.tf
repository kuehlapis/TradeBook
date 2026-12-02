resource "random_password" "db" {
  length  = 32
  special = false # avoids URL-escaping it inside the connection string
}

resource "random_password" "session" {
  length = 64
}

resource "aws_db_subnet_group" "main" {
  name       = var.name
  subnet_ids = aws_subnet.private[*].id
}

resource "aws_db_instance" "main" {
  identifier             = var.name
  engine                 = "postgres"
  engine_version         = "16"
  instance_class         = "db.t4g.micro" # smallest; fine for a few users
  allocated_storage      = 20
  storage_encrypted      = true
  db_name                = "pt"
  username               = "pt"
  password               = random_password.db.result
  db_subnet_group_name   = aws_db_subnet_group.main.name
  vpc_security_group_ids = [aws_security_group.db.id]
  publicly_accessible    = false
  multi_az               = false # shortcut: single AZ halves the cost; enable for real uptime guarantees.

  backup_retention_period   = 7 # daily automatic backups, kept a week
  deletion_protection       = true
  skip_final_snapshot       = false
  final_snapshot_identifier = "${var.name}-final"
}

# SSM Parameter Store SecureString: encrypted, and free (Secrets Manager is $0.40/secret/month).
resource "aws_ssm_parameter" "database_url" {
  name  = "/${var.name}/database_url"
  type  = "SecureString"
  value = "postgresql+psycopg://pt:${random_password.db.result}@${aws_db_instance.main.address}:5432/pt"
}

resource "aws_ssm_parameter" "session_secret" {
  name  = "/${var.name}/session_secret"
  type  = "SecureString"
  value = random_password.session.result
}
