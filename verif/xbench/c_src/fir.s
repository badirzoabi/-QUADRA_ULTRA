	.file	"fir.c"
	.option nopic
	.attribute arch, "rv32i2p1_m2p0"
	.attribute unaligned_access, 0
	.attribute stack_align, 16
	.text
	.align	2
	.globl	fir
	.type	fir, @function
fir:
	ble	a0,zero,.L1
	slli	t4,a1,2
	add	t4,a2,t4
	li	t5,0
	j	.L3
.L4:
	lw	a6,0(a5)
	lw	t3,0(a7)
	mul	a6,a6,t3
	add	t1,t1,a6
	addi	a5,a5,4
	addi	a7,a7,4
	bne	a5,t4,.L4
.L5:
	sw	t1,0(a4)
	addi	t5,t5,1
	addi	a4,a4,4
	addi	a3,a3,4
	beq	a0,t5,.L1
.L3:
	mv	a7,a3
	mv	a5,a2
	li	t1,0
	bgt	a1,zero,.L4
	j	.L5
.L1:
	ret
	.size	fir, .-fir
	.ident	"GCC: (13.2.0-11ubuntu1+12) 13.2.0"
