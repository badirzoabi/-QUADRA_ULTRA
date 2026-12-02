	.file	"vvadd.c"
	.option nopic
	.attribute arch, "rv32i2p1_m2p0"
	.attribute unaligned_access, 0
	.attribute stack_align, 16
	.text
	.align	2
	.globl	vvadd
	.type	vvadd, @function
vvadd:
	ble	a0,zero,.L1
	mv	a5,a1
	slli	a0,a0,2
	add	a1,a1,a0
.L3:
	lw	a4,0(a5)
	lw	a0,0(a2)
	add	a4,a4,a0
	sw	a4,0(a3)
	addi	a5,a5,4
	addi	a2,a2,4
	addi	a3,a3,4
	bne	a5,a1,.L3
.L1:
	ret
	.size	vvadd, .-vvadd
	.ident	"GCC: (13.2.0-11ubuntu1+12) 13.2.0"
