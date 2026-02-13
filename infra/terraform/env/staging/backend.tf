terraform {
  backend "s3" {
    bucket         = "stimulir-terraform-state-231127565109-eu-west-2"
    key            = "stimulir-console/staging/terraform.tfstate"
    region         = "eu-west-2"
    dynamodb_table = "stimulir-terraform-locks"
    encrypt        = true
  }
}

