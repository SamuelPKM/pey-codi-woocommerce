#!/usr/bin/env python3
import aws_cdk as cdk

from stack.codi_stack import CodiStack

app = cdk.App()
CodiStack(app, "PeyCodiWoo", description="Backend del plugin CoDi (pey) para WooCommerce")
app.synth()
